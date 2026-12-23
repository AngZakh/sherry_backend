from typing import Optional, List, Literal
from pydantic import BaseModel, Field
from datetime import date, datetime

class VKAuthRequest(BaseModel):
    vk_id: int
    first_name: str
    last_name: str
    avatar_url: Optional[str] = None
    launch_params: Optional[str] = None
    city: Optional[str] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ItemFeedOut(BaseModel):
    id: int
    owner_vk_id: int
    owner_name: str
    title: str
    description: Optional[str] = None
    reward_type: str
    price_per_day: int
    photos: List[str] = []
    district_name: Optional[str] = None
    category_name: Optional[str] = None
    owner_rating: float

    class Config:
        from_attributes = True


class DistrictOut(BaseModel):
    id: int
    city: str
    name: str
    lat: Optional[float] = None
    lng: Optional[float] = None

    class Config:
        from_attributes = True


class CategoryOut(BaseModel):
    id: int
    name: str
    slug: str

    class Config:
        from_attributes = True

class ReviewOut(BaseModel):
    id: int
    author_name: str
    avatar_url: Optional[str] = None
    rating: int
    comment: Optional[str] = None
    created_at: str
    
class ReviewCreate(BaseModel):
    target_user_vk_id: int
    booking_id: Optional[int] = None
    rating: int = Field(..., ge=1, le=5)
    comment: Optional[str] = Field(None, max_length=1000)

class OwnerInfoOut(BaseModel):
    vk_id: int
    name: str
    avatar_url: Optional[str] = None
    rating: float
    reviews_count: int

class ItemDetailOut(BaseModel):
    id: int
    title: str
    description: Optional[str] = None
    reward_type: str
    price_per_day: int
    photos: List[str] = []
    district_name: Optional[str] = None
    category_name: Optional[str] = None
    status: str = "active"
    owner: OwnerInfoOut
    reviews: List[ReviewOut] = []
    booked_ranges: List[dict] = []


class BookingCreate(BaseModel):
    item_id: int
    start_date: date
    end_date: date
    comment: Optional[str] = None

class BookingOut(BaseModel):
    id: int
    item_id: int
    item_title: str
    item_photo: Optional[str] = None
    renter_vk_id: int
    renter_name: str
    owner_vk_id: int
    owner_name: str
    start_date: date
    end_date: date
    total_price: int
    status: str
    comment: Optional[str] = None
    rejection_reason: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True

class BookingStatusUpdate(BaseModel):
    status: Literal["approved", "rejected", "completed"]  
    rejection_reason: Optional[str] = Field(None, max_length=500)

class ItemCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=1000)
    category_name: str
    district_name: str
    city: str = "Пермь"
    reward_type: Literal["money", "free", "symbolic"] = "money"
    price_per_day: int = Field(0, ge=0)
    reward_details: Optional[str] = None
    photos: List[str] = []
    unavailable_dates: List[date] = []


class ItemUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = Field(None, max_length=1000)
    category_name: Optional[str] = None
    district_name: Optional[str] = None
    city: Optional[str] = None
    reward_type: Optional[Literal["money", "free", "symbolic"]] = None
    price_per_day: Optional[int] = Field(None, ge=0)
    reward_details: Optional[str] = None
    photos: Optional[List[str]] = None
    status: Optional[Literal["active", "hidden"]] = None
    unavailable_dates: Optional[List[date]] = None


class LocationUpdate(BaseModel):
    city: str
    district_name: str


class UserProfileOut(BaseModel):
    vk_id: int
    first_name: str
    last_name: str
    avatar_url: Optional[str] = None
    rating: float
    city: Optional[str] = None
    district_name: Optional[str] = None
    rents_count: int
    reviews_count: int
    reviews: List[ReviewOut] = []
    my_items: List[ItemFeedOut] = []
