import anyio
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.api.deps import get_current_user
from app.core.rate_limit import RateLimiter, client_key, reject_if_limited
from app.db.session import get_db
from app.models.resume import Resume
from app.models.user import User
from app.schemas.user import UserCreate, UserResponse, Token
from app.core.security import get_password_hash, verify_password, create_access_token
from app.services.rag import clear_rag_cache
from app.services.vector_db import VectorDBService

router = APIRouter()

# In-memory brute-force / spam protection (per-process).
# Login only records *failures* so legitimate users are never throttled;
# registration records *every* attempt so fresh-account spam is bounded.
_LOGIN_LIMIT = 10
_REGISTER_LIMIT = 10
_WINDOW_SECONDS = 60

login_limiter = RateLimiter(limit=_LOGIN_LIMIT, window_seconds=_WINDOW_SECONDS)
register_limiter = RateLimiter(limit=_REGISTER_LIMIT, window_seconds=_WINDOW_SECONDS)

# Precomputed hash used to equalize the timing of the "user not found" path
# with the wrong-password path, preventing account enumeration over the network.
_dummy_hash: str | None = None


def _dummy_password_hash() -> str:
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = get_password_hash("timing-equalizer-dummy")
    return _dummy_hash


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(request: Request, user_in: UserCreate, db: AsyncSession = Depends(get_db)):
    reject_if_limited(
        register_limiter, request,
        detail="Too many registration attempts from this client. Try again later."
    )

    # Check if user already exists
    result = await db.execute(select(User).where(User.email == user_in.email))
    existing_user = result.scalars().first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The user with this email already exists in the system.",
        )

    hashed_password = await anyio.to_thread.run_sync(get_password_hash, user_in.password)
    db_obj = User(
        email=user_in.email,
        hashed_password=hashed_password,
        role="candidate"
    )
    db.add(db_obj)
    try:
        await db.commit()
        await db.refresh(db_obj)
    except IntegrityError:
        # Race between the pre-check SELECT and the commit: another request
        # registered the same email first. Treat it like the duplicate case.
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The user with this email already exists in the system.",
        )
    return UserResponse.model_validate(db_obj)

@router.post("/token", response_model=Token)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db)
):
    normalized_email = form_data.username.strip().lower()
    # Keep failures isolated per account as well as per client. A successful
    # login to one account must not reset brute-force attempts against another.
    key = f"{client_key(request)}:{normalized_email}"

    # Enforce lockout before querying the DB or running bcrypt so blocked
    # attackers cannot guess the right password or burn CPU.
    if login_limiter.is_limited(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Try again later.",
            headers={"Retry-After": str(login_limiter.window_seconds)},
        )

    # Retrieve user
    result = await db.execute(select(User).where(User.email == normalized_email))
    user = result.scalars().first()

    # Timing equalizer: hash a dummy password when the email is unknown so the
    # response time matches the wrong-password path (prevents account enumeration).
    target_hash = user.hashed_password if user is not None else _dummy_password_hash()
    password_ok = await anyio.to_thread.run_sync(verify_password, form_data.password, target_hash)
    if user is not None and password_ok:
        # Successful login resets the failure counter for this client
        login_limiter.clear(key)

        access_token = create_access_token(subject=user.id)
        return Token(access_token=access_token, token_type="bearer")

    reject_if_limited(
        login_limiter, request,
        detail="Too many failed login attempts. Try again later.",
        key=key,
    )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Incorrect email or password",
    )


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    """Return the authenticated candidate's account metadata."""
    return UserResponse.model_validate(current_user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete the authenticated account, all owned resumes, and their Qdrant vectors."""
    resumes_result = await db.execute(select(Resume.id).where(Resume.user_id == current_user.id))
    resume_ids = [row[0] for row in resumes_result.all()]
    if resume_ids:
        vector_db = VectorDBService()
        for rid in resume_ids:
            try:
                await vector_db.delete_resume_points(resume_id=rid)
            except Exception:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Account deletion is temporarily unavailable. Please try again later.",
                )

    await db.execute(delete(Resume).where(Resume.user_id == current_user.id))
    await db.delete(current_user)
    await db.commit()
    clear_rag_cache()
    return None
