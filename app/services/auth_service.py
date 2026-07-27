from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.repositories.auth_repository import AuthRepository
from app.schemas.auth import DemoAccountRead, LoginResponse, UserProfileRead
from app.services.login_rate_limiter import LoginRateLimiter


class AuthService:
    DEMO_ACCOUNTS = (
        {
            "username": "business",
            "display_name": "业务发起部门",
            "role": "business",
            "department": "客户服务中心",
        },
        {
            "username": "manager",
            "display_name": "上级审核",
            "role": "manager",
            "department": "客户服务中心",
        },
        {
            "username": "procurement",
            "display_name": "采购部门",
            "role": "procurement",
            "department": "采购部",
        },
        {
            "username": "legal",
            "display_name": "法务部门",
            "role": "legal",
            "department": "法务部",
        },
        {
            "username": "admin",
            "display_name": "管理员",
            "role": "admin",
            "department": "平台运营中心",
        },
    )

    def __init__(
        self,
        repository: AuthRepository,
        *,
        session_ttl_hours: int = 12,
        demo_mode: bool = False,
        rate_limiter: LoginRateLimiter | None = None,
    ) -> None:
        self.repository = repository
        self.session_ttl = timedelta(hours=max(session_ttl_hours, 1))
        self.demo_mode = demo_mode
        self.rate_limiter = rate_limiter or LoginRateLimiter(redis_url="")

    def seed_demo_users(self, db: Session) -> None:
        if not self.demo_mode:
            return
        existing = {user.username for user in self.repository.list_users(db)}
        for account in self.DEMO_ACCOUNTS:
            if account["username"] in existing:
                continue
            self.repository.create_user(
                db,
                username=account["username"],
                password_hash=self.hash_password(account["username"]),
                display_name=account["display_name"],
                role=account["role"],
                department=account["department"],
            )
        db.commit()

    def list_demo_accounts(self) -> list[DemoAccountRead]:
        if not self.demo_mode:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Demo accounts are disabled.")
        return [DemoAccountRead(**account) for account in self.DEMO_ACCOUNTS]

    def login(self, db: Session, *, username: str, password: str, client_key: str = "") -> LoginResponse:
        identity = f"{client_key}:{username.strip().lower()}"
        retry_after = self.rate_limiter.retry_after(identity)
        if retry_after:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Try again later.",
                headers={"Retry-After": str(retry_after)},
            )
        user = self.repository.get_user_by_username(db, username.strip())
        if user is None or user.status != "active" or not self.verify_password(password, user.password_hash):
            self.rate_limiter.record_failure(identity)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误。")
        self.rate_limiter.reset(identity)
        if not user.password_hash.startswith("scrypt$"):
            user.password_hash = self.hash_password(password)
        token = secrets.token_hex(24)
        self.repository.create_session(db, token=self.session_token_digest(token), user_id=user.id)
        db.commit()
        return LoginResponse(token=token, user=UserProfileRead.model_validate(user))

    def logout(self, db: Session, token: str) -> None:
        self.repository.delete_session(db, self.session_token_digest(token))
        db.commit()

    def get_user_by_token(self, db: Session, token: str) -> UserProfileRead:
        token_digest = self.session_token_digest(token)
        session = self.repository.get_session(db, token_digest)
        if session is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录已失效，请重新登录。")
        if datetime.now(UTC).replace(tzinfo=None) - session.created_at > self.session_ttl:
            self.repository.delete_session(db, token_digest)
            db.commit()
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录已过期，请重新登录。")
        user = self.repository.get_user(db, session.user_id)
        if user is None or user.status != "active":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="当前账号不可用。")
        return UserProfileRead.model_validate(user)

    @staticmethod
    def session_token_digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def hash_password(raw_password: str) -> str:
        salt = secrets.token_bytes(16)
        derived = hashlib.scrypt(
            raw_password.encode("utf-8"),
            salt=salt,
            n=2**14,
            r=8,
            p=1,
            dklen=32,
        )
        return f"scrypt$16384$8$1${salt.hex()}${derived.hex()}"

    @staticmethod
    def verify_password(raw_password: str, encoded: str) -> bool:
        if encoded.startswith("scrypt$"):
            try:
                _name, n, r, p, salt_hex, expected_hex = encoded.split("$", 5)
                actual = hashlib.scrypt(
                    raw_password.encode("utf-8"),
                    salt=bytes.fromhex(salt_hex),
                    n=int(n),
                    r=int(r),
                    p=int(p),
                    dklen=len(bytes.fromhex(expected_hex)),
                )
                return secrets.compare_digest(actual.hex(), expected_hex)
            except (ValueError, TypeError):
                return False
        legacy = hashlib.sha256(raw_password.encode("utf-8")).hexdigest()
        return secrets.compare_digest(legacy, encoded)
