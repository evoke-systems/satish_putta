from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

# Ensure asyncpg driver prefix
_url = settings.DATABASE_URL
if _url.startswith("postgresql://"):
    _url = _url.replace("postgresql://", "postgresql+asyncpg://", 1)
elif _url.startswith("postgres://"):
    _url = _url.replace("postgres://", "postgresql+asyncpg://", 1)

# Supabase and other remote hosts require SSL (disable cert verification for
# Supabase pooler which uses an internal CA not in the Windows/system trust store)
import ssl as _ssl_mod
_is_remote = not any(h in _url for h in ["localhost", "127.0.0.1"])
if _is_remote:
    _ssl_ctx = _ssl_mod.create_default_context()
    _ssl_ctx.check_hostname = False
    _ssl_ctx.verify_mode = _ssl_mod.CERT_NONE
    _connect_args = {
        "ssl": _ssl_ctx,
        # Prevent hanging SSL handshakes from propagating CancelledError into
        # request handlers (common with Supabase pooler on Python 3.14 asyncio).
        "timeout": 15,
        # pgBouncer (Supabase Transaction-mode pooler) does not support named
        # prepared statements — disable the cache to avoid protocol errors.
        "prepared_statement_cache_size": 0,
        # statement_timeout must be set as a server-side GUC, not a connect() kwarg
        "server_settings": {"statement_timeout": "30000"},
    }
else:
    _connect_args = {}

engine = create_async_engine(
    _url,
    echo=False,
    # Do NOT use pool_pre_ping with asyncpg + Supabase pooler — the ping's
    # CancelledError escapes and crashes every subsequent request handler.
    pool_pre_ping=False,
    # Recycle connections before the server-side idle timeout drops them.
    pool_recycle=180,
    pool_size=5,
    max_overflow=5,
    pool_timeout=20,
    connect_args=_connect_args,
)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
