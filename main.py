import base64
import hashlib
import hmac
import io
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qsl, urlencode

import jwt
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

import models
import schemas
from database import engine, get_db

from fastapi.responses import JSONResponse
import traceback

load_dotenv()
models.Base.metadata.create_all(bind=engine)

SECRET_KEY = os.getenv("SECRET_KEY")
VK_APP_SECRET = os.getenv("VK_APP_SECRET")
ALGORITHM = os.getenv("ALGORITHM")
ENV = os.getenv("ENV")


ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_PIL_FORMATS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
MAX_UPLOAD_SIZE = 10 * 1024 * 1024  #10 мб


app = FastAPI(title="Sherry Local Sharing API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://vk.ru",
        "https://vk.com",
        "https://vk-apps.ru",
        "http://localhost:5173"
    ],
    allow_origin_regex=r"^https://.*\.pages(-ac)?\.vk-apps\.ru$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOAD_DIR = "/data/uploads" if os.path.exists("/data") else "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")



def verify_vk_signature(launch_params: str, secret_key: str) -> bool:
    #Официальный алгоритм проверки подписи параметров запуска VK Mini Apps
    query = dict(parse_qsl(launch_params.lstrip("?"), keep_blank_values=True))
    vk_sign = query.get("sign")
    if not vk_sign:
        return False

    vk_subset = sorted((k, v) for k, v in query.items() if k.startswith("vk_"))
    encoded_params = urlencode(vk_subset).encode("utf-8")

    digest = hmac.new(secret_key.encode("utf-8"), encoded_params, hashlib.sha256).digest()
    calculated_sign = base64.urlsafe_b64encode(digest).decode("utf-8").rstrip("=")

    return hmac.compare_digest(calculated_sign, vk_sign)


def get_current_user(authorization: Optional[str] = Header(None), db: Session = Depends(get_db)) -> models.User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Требуется авторизация")
    token = authorization.split(" ")[1]
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        vk_id = int(payload.get("sub"))
    except Exception:
        raise HTTPException(status_code=401, detail="Недействительный или истекший токен")

    user = db.query(models.User).filter(models.User.vk_id == vk_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    return user


@app.post("/api/auth/vk", response_model=schemas.TokenResponse, tags=["Вход"])
def auth_vk(user_data: schemas.VKAuthRequest, db: Session = Depends(get_db)):
    if ENV != "dev" or user_data.launch_params:
        if not user_data.launch_params or not verify_vk_signature(user_data.launch_params, VK_APP_SECRET):
            raise HTTPException(status_code=403, detail="Неверная подпись параметров запуска ВК")

    user = db.query(models.User).filter(models.User.vk_id == user_data.vk_id).first()
    if not user:
        user = models.User(
            vk_id=user_data.vk_id,
            first_name=user_data.first_name,
            last_name=user_data.last_name,
            avatar_url=user_data.avatar_url,
        )
        db.add(user)
    else:
        user.first_name = user_data.first_name
        user.last_name = user_data.last_name
        user.avatar_url = user_data.avatar_url
    db.commit()

    payload = {
        "sub": str(user.vk_id),
        "exp": datetime.now(timezone.utc) + timedelta(days=7)
    }
    token = jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
    return {"access_token": token, "token_type": "bearer"}


@app.get("/api/districts", response_model=list[schemas.DistrictOut], tags=["Справочники"])
def get_districts(city: Optional[str] = Query(None), db: Session = Depends(get_db)):
    query = db.query(models.District)
    if city:
        query = query.filter(models.District.city.ilike(city.strip()))
    return query.all()


@app.get("/api/categories", response_model=list[schemas.CategoryOut], tags=["Справочники"])
def get_categories(db: Session = Depends(get_db)):
    return db.query(models.Category).all()


@app.get("/api/items/feed", response_model=list[schemas.ItemFeedOut], tags=["Вещи"])
def get_items_feed(
    q: Optional[str] = Query(None, description="Поиск по названию или описанию"),
    category: Optional[str] = Query(None, description="Название категории"),
    category_id: Optional[int] = Query(None, description="ID категории"),
    district: Optional[str] = Query(None, description="Название района"),
    district_id: Optional[int] = Query(None, description="ID района"),
    reward_type: Optional[str] = Query(None, description="Тип оплаты: free, symbolic или money"),
    min_price: Optional[int] = Query(None, description="Минимальная цена за день"),
    max_price: Optional[int] = Query(None, description="Максимальная цена за день"),
    high_rating_only: bool = Query(False, description="Только владельцы с рейтингом >= 4.8"),
    date_start: Optional[date] = Query(None, description="Дата начала аренды (YYYY-MM-DD)"),
    date_end: Optional[date] = Query(None, description="Дата окончания аренды (YYYY-MM-DD)"),
    db: Session = Depends(get_db)
):
    query = (
        db.query(models.Item)
        .options(
            joinedload(models.Item.owner),
            joinedload(models.Item.district),
            joinedload(models.Item.category),
        )
        .outerjoin(models.Category)
        .outerjoin(models.District)
        .join(models.User, models.Item.owner_vk_id == models.User.vk_id)
        .filter(models.Item.status == "active")
    )

    if q:
        query = query.filter(
            or_(
                models.Item.title.ilike(f"%{q}%"),
                models.Item.description.ilike(f"%{q}%")
            )
        )

    if category and category != "Все вещи":
        query = query.filter(models.Category.name.ilike(category))

    if category_id:
        query = query.filter(models.Item.category_id == category_id)

    if district and district != "Весь город":
        clean_district = district.replace(" район", "").strip()
        query = query.filter(models.District.name.ilike(f"%{clean_district}%"))

    if district_id:
        query = query.filter(models.Item.district_id == district_id)

    if reward_type:
        query = query.filter(models.Item.reward_type == reward_type)

    if min_price is not None:
        query = query.filter(models.Item.price_per_day >= min_price)

    if max_price is not None:
        query = query.filter(models.Item.price_per_day <= max_price)

    if high_rating_only:
        query = query.filter(models.User.rating >= 4.8)

    if date_start:
        end = date_end or date_start
        busy_by_bookings = db.query(models.Booking.item_id).filter(
            models.Booking.status == "approved",
            models.Booking.start_date <= end,
            models.Booking.end_date >= date_start
        )
        busy_by_owner = db.query(models.ItemUnavailability.item_id).filter(
            models.ItemUnavailability.start_date <= end,
            models.ItemUnavailability.end_date >= date_start
        )
        query = query.filter(
            ~models.Item.id.in_(busy_by_bookings),
            ~models.Item.id.in_(busy_by_owner)
        )

    items = query.all()
    return [
        schemas.ItemFeedOut(
            id=item.id,
            owner_vk_id=item.owner_vk_id,
            owner_name=item.owner.first_name if item.owner else "Сосед",
            title=item.title,
            description=item.description,
            reward_type=item.reward_type,
            price_per_day=item.price_per_day,
            photos=item.photos or [],
            district_name=item.district.name if item.district else None,
            category_name=item.category.name if item.category else None,
            owner_rating=float(item.owner.rating) if item.owner and item.owner.rating is not None else 0.0
        )
        for item in items
    ]


@app.get("/api/items/{item_id}", response_model=schemas.ItemDetailOut, tags=["Вещи"])
def get_item_detail(item_id: int, db: Session = Depends(get_db)):
    item = db.query(models.Item).filter(models.Item.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Вещь не найдена")

    owner = db.query(models.User).filter(models.User.vk_id == item.owner_vk_id).first()
    district_obj = db.query(models.District).filter(models.District.id == item.district_id).first()
    cat_obj = db.query(models.Category).filter(models.Category.id == item.category_id).first()

    # Реальные отзывы о владельце из таблицы reviews
    db_reviews = (
        db.query(models.Review)
        .join(models.Booking, models.Review.booking_id == models.Booking.id)
        .filter(models.Booking.item_id == item.id)
        .order_by(models.Review.created_at.desc())
        .all()
    )

    reviews_list = []
    for rev in db_reviews:
        author = db.query(models.User).filter(models.User.vk_id == rev.reviewer_vk_id).first()
        reviews_list.append(schemas.ReviewOut(
            id=rev.id,
            author_name=f"{author.first_name} {author.last_name}".strip() if author else "Пользователь ВК",
            avatar_url=author.avatar_url if author else None,
            rating=rev.rating,
            comment=rev.text,
            created_at=rev.created_at.strftime("%d.%m.%Y") if rev.created_at else "Недавно"
        ))

    # Занятые интервалы дат из bookings и item_unavailability
    booked_ranges = []
    bookings = db.query(models.Booking).filter(
        models.Booking.item_id == item.id,
        models.Booking.status == "approved"
    ).all()
    for b in bookings:
        booked_ranges.append({"start": str(b.start_date), "end": str(b.end_date)})

    unavail = db.query(models.ItemUnavailability).filter(
        models.ItemUnavailability.item_id == item.id
    ).all()
    for u in unavail:
        booked_ranges.append({"start": str(u.start_date), "end": str(u.end_date)})

    total_owner_reviews = (
        db.query(models.Review)
        .filter(models.Review.target_user_vk_id == item.owner_vk_id)
        .count()
    )

    return schemas.ItemDetailOut(
        id=item.id,
        title=item.title,
        description=item.description,
        reward_type=item.reward_type,
        price_per_day=item.price_per_day,
        photos=item.photos or [],
        district_name=district_obj.name if district_obj else None,
        category_name=cat_obj.name if cat_obj else None,
        status=item.status or "active",
        owner=schemas.OwnerInfoOut(
            vk_id=owner.vk_id if owner else item.owner_vk_id,
            name=f"{owner.first_name} {owner.last_name}".strip() if owner else "Сосед",
            avatar_url=owner.avatar_url if owner else None,
            rating=float(owner.rating) if owner and owner.rating is not None else 0.0,
            reviews_count=total_owner_reviews
        ),
        reviews=reviews_list,
        booked_ranges=booked_ranges
    )


@app.post("/api/upload", tags=["Файлы"])
async def upload_photo(
    file: UploadFile = File(...),
    current_user: models.User = Depends(get_current_user)
):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Разрешены только JPG, PNG и WEBP")

    content = await file.read()
    if len(content) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=400, detail="Файл слишком большой (макс. 10 МБ)")

    # Проверяем, что внутри файла действительно допустимое изображение
    try:
        with Image.open(io.BytesIO(content)) as img:
            img.verify()
            real_format = img.format
    except (UnidentifiedImageError, Exception):
        raise HTTPException(status_code=400, detail="Файл повреждён или не является изображением")

    if real_format not in ALLOWED_PIL_FORMATS:
        raise HTTPException(status_code=400, detail="Неподдерживаемый формат изображения")

    #присваиваем расширение строго по реальному формату файла, а не по имени от клиента
    safe_ext = ALLOWED_PIL_FORMATS[real_format]
    unique_name = f"{uuid.uuid4()}{safe_ext}"
    file_path = os.path.join(UPLOAD_DIR, unique_name)

    with open(file_path, "wb") as buffer:
        buffer.write(content)

    return {"url": f"/uploads/{unique_name}"}


@app.post("/api/bookings", response_model=schemas.BookingOut, tags=["Бронирование"])
def create_booking(
    req: schemas.BookingCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    item = db.query(models.Item).filter(models.Item.id == req.item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Вещь не найдена")
    if item.owner_vk_id == current_user.vk_id:
        raise HTTPException(status_code=400, detail="Нельзя забронировать собственную вещь")
    if req.end_date < req.start_date:
        raise HTTPException(status_code=400, detail="Дата окончания не может быть раньше даты начала")

    overlap_booking = db.query(models.Booking).filter(
        models.Booking.item_id == item.id,
        models.Booking.status == "approved",
        models.Booking.start_date <= req.end_date,
        models.Booking.end_date >= req.start_date
    ).first()
    if overlap_booking:
        raise HTTPException(status_code=409, detail="Выбранные даты уже заняты")

    overlap_unavail = db.query(models.ItemUnavailability).filter(
        models.ItemUnavailability.item_id == item.id,
        models.ItemUnavailability.start_date <= req.end_date,
        models.ItemUnavailability.end_date >= req.start_date
    ).first()
    if overlap_unavail:
        raise HTTPException(status_code=409, detail="Владелец закрыл эти даты для аренды")

    booking = models.Booking(
        item_id=item.id,
        requester_vk_id=current_user.vk_id,
        start_date=req.start_date,
        end_date=req.end_date,
        status="pending",
        comment=req.comment
    )
    db.add(booking)
    db.commit()
    db.refresh(booking)

    days = (booking.end_date - booking.start_date).days + 1
    total_price = days * item.price_per_day if item.reward_type == "money" else 0
    owner = db.query(models.User).filter(models.User.vk_id == item.owner_vk_id).first()

        days = (booking.end_date - booking.start_date).days + 1
    total_price = int((item.price_per_day or 0) * max(1, days))

    return schemas.BookingOut(
        id=booking.id,
        item_id=item.id,
        item_title=item.title,
        item_photo=item.photos[0] if item.photos else None,
        renter_vk_id=current_user.vk_id,
        renter_name=f"{current_user.first_name} {current_user.last_name}".strip(),
        owner_vk_id=item.owner_vk_id,
        owner_name=f"{owner.first_name} {owner.last_name}".strip() if owner else "Владелец",
        start_date=booking.start_date,
        end_date=booking.end_date,
        total_price=total_price,
        status=booking.status,
        comment=booking.comment,
        rejection_reason=booking.rejection_reason,
        created_at=booking.created_at,
    )

@app.get("/api/bookings", response_model=list[schemas.BookingOut], tags=["Бронирование"])
def get_my_bookings(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    bookings = (
        db.query(models.Booking)
        .options(
            joinedload(models.Booking.requester),
            joinedload(models.Booking.item).joinedload(models.Item.owner),
        )
        .join(models.Item, models.Booking.item_id == models.Item.id)
        .filter(
            or_(
                models.Booking.requester_vk_id == current_user.vk_id,
                models.Item.owner_vk_id == current_user.vk_id
            )
        )
        .order_by(models.Booking.id.desc())
        .all()
    )
    result = []
    for b in bookings:
        item = b.item
        renter = b.requester
        owner = item.owner if item else None
        days = (b.end_date - b.start_date).days + 1
        total_price = days * item.price_per_day if item and item.reward_type == "money" else 0

        result.append(schemas.BookingOut(
            id=b.id,
            item_id=b.item_id,
            item_title=item.title if item else "Вещь",
            item_photo=item.photos[0] if item and item.photos else None,
            renter_vk_id=b.requester_vk_id,
            renter_name=f"{renter.first_name} {renter.last_name}".strip() if renter else "Арендатор",
            owner_vk_id=item.owner_vk_id if item else 0,
            owner_name=f"{owner.first_name} {owner.last_name}".strip() if owner else "Владелец",
            start_date=b.start_date,
            end_date=b.end_date,
            total_price=total_price,
            status=b.status,
            comment=b.comment,
            rejection_reason=b.rejection_reason,
            created_at=b.created_at,
            updated_at=b.updated_at
        ))
    return result

@app.patch("/api/bookings/{booking_id}/status", response_model=schemas.BookingOut, tags=["Бронирование"])
def update_booking_status(
    booking_id: int,
    req: schemas.BookingStatusUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Бронь не найдена")

    item = db.query(models.Item).filter(models.Item.id == booking.item_id).first()
    if not item or item.owner_vk_id != current_user.vk_id:
        raise HTTPException(status_code=403, detail="Только владелец вещи может менять статус заявки")

    if req.status == "approved":
        conflict = db.query(models.Booking).filter(
            models.Booking.item_id == item.id,
            models.Booking.id != booking.id,
            models.Booking.status == "approved",
            models.Booking.start_date <= booking.end_date,
            models.Booking.end_date >= booking.start_date
        ).first()
        if conflict:
            raise HTTPException(status_code=409, detail="На эти даты уже подтверждена другая заявка")

    booking.status = req.status
    booking.rejection_reason = req.rejection_reason
    booking.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(booking)

    days = (booking.end_date - booking.start_date).days + 1
    total_price = days * item.price_per_day if item.reward_type == "money" else 0
    renter = db.query(models.User).filter(models.User.vk_id == booking.requester_vk_id).first()

    return schemas.BookingOut(
        id=booking.id,
        item_id=item.id,
        item_title=item.title,
        item_photo=item.photos[0] if item.photos else None,
        renter_vk_id=booking.requester_vk_id,
        renter_name=f"{renter.first_name} {renter.last_name}".strip() if renter else "Арендатор",
        owner_vk_id=current_user.vk_id,
        owner_name=f"{current_user.first_name} {current_user.last_name}".strip(),
        start_date=booking.start_date,
        end_date=booking.end_date,
        total_price=total_price,
        status=booking.status,
        comment=booking.comment,
        rejection_reason=booking.rejection_reason,
        created_at=booking.created_at,
        updated_at=booking.updated_at
    )

@app.get("/api/users/me/favorites", response_model=list[int], tags=["Избранное"])
def get_my_favorites(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    favs = db.query(models.Favorite).filter(models.Favorite.user_vk_id == current_user.vk_id).all()
    return [f.item_id for f in favs]


@app.post("/api/users/me/favorites/{item_id}", tags=["Избранное"])
def add_favorite(
    item_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    item = db.query(models.Item).filter(models.Item.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Вещь не найдена")

    existing = db.query(models.Favorite).filter(
        models.Favorite.user_vk_id == current_user.vk_id,
        models.Favorite.item_id == item_id
    ).first()

    if not existing:
        fav = models.Favorite(user_vk_id=current_user.vk_id, item_id=item_id)
        db.add(fav)
        db.commit()

    return {"status": "added", "item_id": item_id}


@app.delete("/api/users/me/favorites/{item_id}", tags=["Избранное"])
def remove_favorite(
    item_id: int,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    fav = db.query(models.Favorite).filter(
        models.Favorite.user_vk_id == current_user.vk_id,
        models.Favorite.item_id == item_id
    ).first()

    if fav:
        db.delete(fav)
        db.commit()

    return {"status": "removed", "item_id": item_id}

@app.post("/api/reviews", response_model=schemas.ReviewOut, tags=["Отзывы"])
def create_review(
    req: schemas.ReviewCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if req.target_user_vk_id == current_user.vk_id:
        raise HTTPException(status_code=400, detail="Нельзя оставить отзыв самому себе")
    if req.rating < 1 or req.rating > 5:
        raise HTTPException(status_code=400, detail="Оценка должна быть от 1 до 5")

    target_user = db.query(models.User).filter(models.User.vk_id == req.target_user_vk_id).first()
    if not target_user:
        raise HTTPException(status_code=404, detail="Получатель отзыва не найден")

    # Ищем реальную бронь между текущим пользователем и владельцем вещи
    booking_query = (
        db.query(models.Booking)
        .join(models.Item, models.Booking.item_id == models.Item.id)
        .filter(
            models.Booking.requester_vk_id == current_user.vk_id,
            models.Item.owner_vk_id == req.target_user_vk_id,
            models.Booking.status == "approved"
        )
    )
    if req.booking_id:
        booking_query = booking_query.filter(models.Booking.id == req.booking_id)

    booking = booking_query.order_by(models.Booking.id.desc()).first()
    if not booking:
        raise HTTPException(
            status_code=403,
            detail="Оставить отзыв можно только после бронирования вещи у этого владельца"
        )
    already_reviewed = (
        db.query(models.Review)
        .join(models.Booking, models.Review.booking_id == models.Booking.id)
        .filter(
            models.Booking.item_id == booking.item_id,
            models.Review.reviewer_vk_id == current_user.vk_id
        )
        .first()
    )
    if already_reviewed:
        raise HTTPException(status_code=400, detail="Вы уже оставили отзыв на эту вещь")

    review = models.Review(
        booking_id=booking.id,
        reviewer_vk_id=current_user.vk_id,
        target_user_vk_id=req.target_user_vk_id,
        rating=req.rating,
        text=req.comment
    )
    db.add(review)
    db.commit()
    db.refresh(review)

    avg_rating = db.query(func.avg(models.Review.rating)).filter(
        models.Review.target_user_vk_id == req.target_user_vk_id
    ).scalar()
    if avg_rating is not None:
        target_user.rating = round(float(avg_rating), 2)
        db.commit()

    return schemas.ReviewOut(
        id=review.id,
        author_name=f"{current_user.first_name} {current_user.last_name}".strip(),
        avatar_url=current_user.avatar_url,
        rating=review.rating,
        comment=review.text,
        created_at=review.created_at.strftime("%d.%m.%Y") if review.created_at else "Только что"
    )

@app.post("/api/items", response_model=schemas.ItemFeedOut, tags=["Вещи"])
def create_item(
    req: schemas.ItemCreate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    category = db.query(models.Category).filter(models.Category.name.ilike(req.category_name.strip())).first()
    if not category:
        category = db.query(models.Category).first()

    clean_district = req.district_name.replace(" район", "").strip()
    district = db.query(models.District).filter(
        models.District.city.ilike(req.city.strip()),
        models.District.name.ilike(f"%{clean_district}%")
    ).first()
    if not district:
        district = db.query(models.District).first()

    new_item = models.Item(
        owner_vk_id=current_user.vk_id,
        category_id=category.id,
        district_id=district.id,
        title=req.title.strip(),
        description=req.description,
        reward_type=req.reward_type,
        price_per_day=req.price_per_day,
        reward_details=req.reward_details,
        photos=req.photos,
        status="active"
    )
    db.add(new_item)
    db.commit()
    db.refresh(new_item)

    for d in req.unavailable_dates:
        db.add(models.ItemUnavailability(item_id=new_item.id, start_date=d, end_date=d))
    db.commit()

    return schemas.ItemFeedOut(
        id=new_item.id,
        owner_vk_id=current_user.vk_id,
        owner_name=current_user.first_name,
        title=new_item.title,
        description=new_item.description,
        reward_type=new_item.reward_type,
        price_per_day=new_item.price_per_day,
        photos=new_item.photos or [],
        district_name=district.name if district else None,
        category_name=category.name if category else None,
        owner_rating=float(current_user.rating or 0.0)
    )


@app.delete("/api/items/{item_id}", tags=["Вещи"])
def delete_item(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user)
):
    item = db.query(models.Item).filter(models.Item.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Вещь не найдена")
    if item.owner_vk_id != current_user.vk_id:
        raise HTTPException(status_code=403, detail="Можно удалять только свои объявления")

    # Проверяем, нет ли активных подтверждённых броней
    active_bookings = db.query(models.Booking).filter(
        models.Booking.item_id == item_id,
        models.Booking.status == "approved"
    ).first()
    if active_bookings:
        raise HTTPException(status_code=400, detail="Нельзя удалить вещь с подтверждённой бронью")

    db.query(models.ItemUnavailability).filter(models.ItemUnavailability.item_id == item_id).delete()
    db.query(models.Favorite).filter(models.Favorite.item_id == item_id).delete()
    db.query(models.Booking).filter(models.Booking.item_id == item_id).delete()
    db.delete(item)
    db.commit()

    return {"status": "deleted", "item_id": item_id}


@app.patch("/api/items/{item_id}", tags=["Вещи"])
def update_item(
    item_id: int,
    req: schemas.ItemUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    item = db.query(models.Item).filter(models.Item.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Вещь не найдена")
    if item.owner_vk_id != current_user.vk_id:
        raise HTTPException(status_code=403, detail="Нет прав на редактирование")

    if req.title is not None:
        item.title = req.title.strip()
    if req.description is not None:
        item.description = req.description
    if req.reward_type is not None:
        item.reward_type = req.reward_type
    if req.price_per_day is not None:
        item.price_per_day = req.price_per_day
    if req.reward_details is not None:
        item.reward_details = req.reward_details
    if req.photos is not None:
        item.photos = req.photos
    if req.status is not None:
        item.status = req.status

    if req.category_name is not None:
        cat = db.query(models.Category).filter(models.Category.name.ilike(req.category_name.strip())).first()
        if cat:
            item.category_id = cat.id

    if req.district_name is not None:
        clean_d = req.district_name.replace(" район", "").strip()
        q = db.query(models.District).filter(models.District.name.ilike(f"%{clean_d}%"))
        if req.city:
            q = q.filter(models.District.city.ilike(req.city.strip()))
        dist = q.first()
        if dist:
            item.district_id = dist.id

    if req.unavailable_dates is not None:
        db.query(models.ItemUnavailability).filter(models.ItemUnavailability.item_id == item.id).delete()
        for d in req.unavailable_dates:
            db.add(models.ItemUnavailability(item_id=item.id, start_date=d, end_date=d))

    db.commit()
    return {"status": "updated", "id": item.id}


@app.get("/api/users/me", response_model=schemas.UserProfileOut, tags=["Профиль"])
def get_my_profile(
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    district = db.query(models.District).filter(models.District.id == current_user.district_id).first()

    rents_count = db.query(models.Booking).filter(
        models.Booking.requester_vk_id == current_user.vk_id,
        models.Booking.status == "approved"
    ).count()

    db_reviews = (
        db.query(models.Review)
        .options(joinedload(models.Review.reviewer))
        .filter(models.Review.target_user_vk_id == current_user.vk_id)
        .order_by(models.Review.created_at.desc())
        .all()
    )
    reviews_out = [
        schemas.ReviewOut(
            id=rev.id,
            author_name=f"{rev.reviewer.first_name} {rev.reviewer.last_name}".strip() if rev.reviewer else "Пользователь ВК",
            avatar_url=rev.reviewer.avatar_url if rev.reviewer else None,
            rating=rev.rating,
            comment=rev.text,
            created_at=rev.created_at.strftime("%d.%m.%Y") if rev.created_at else "Недавно"
        )
        for rev in db_reviews
    ]

    user_items = (
        db.query(models.Item)
        .options(joinedload(models.Item.district), joinedload(models.Item.category))
        .filter(models.Item.owner_vk_id == current_user.vk_id)
        .order_by(models.Item.id.desc())
        .all()
    )
    my_items_out = [
        schemas.ItemFeedOut(
            id=it.id,
            owner_vk_id=current_user.vk_id,
            owner_name=current_user.first_name,
            title=it.title,
            description=it.description,
            reward_type=it.reward_type,
            price_per_day=it.price_per_day,
            photos=it.photos or [],
            district_name=it.district.name if it.district else None,
            category_name=it.category.name if it.category else None,
            owner_rating=float(current_user.rating or 0.0)
        )
        for it in user_items
    ]
    return schemas.UserProfileOut(
        vk_id=current_user.vk_id,
        first_name=current_user.first_name,
        last_name=current_user.last_name,
        avatar_url=current_user.avatar_url,
        rating=float(current_user.rating or 0.0),
        city=district.city if district else None,
        district_name=district.name if district else None,
        rents_count=rents_count,
        reviews_count=len(reviews_out),
        reviews=reviews_out,
        my_items=my_items_out
    )


@app.patch("/api/users/me/location", tags=["Профиль"])
def update_my_location(
    req: schemas.LocationUpdate,
    current_user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    clean_d = req.district_name.replace(" район", "").strip()
    district = db.query(models.District).filter(
        models.District.city.ilike(req.city.strip()),
        models.District.name.ilike(f"%{clean_d}%")
    ).first()
    if not district:
        raise HTTPException(status_code=404, detail="Район не найден")

    current_user.district_id = district.id
    db.commit()
    return {"city": district.city, "district_name": district.name}
