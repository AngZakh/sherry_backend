from sqlalchemy import Column, Integer, BigInteger, String, Text, Numeric, Date, DateTime, ForeignKey, SmallInteger, Float
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from database import Base


class District(Base):
    __tablename__ = "districts"
    id = Column(Integer, primary_key=True, index=True)
    city = Column(String(100), nullable=False)
    name = Column(String(100), nullable=False)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)

class Category(Base):
    __tablename__ = "categories"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    slug = Column(String(100), unique=True, nullable=False)


class User(Base):
    __tablename__ = "users"
    vk_id = Column(BigInteger, primary_key=True, index=True)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    avatar_url = Column(Text, nullable=True)
    rating = Column(Numeric(3, 2), default=0.00)
    district_id = Column(Integer, ForeignKey("districts.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    district = relationship("District")


class Item(Base):
    __tablename__ = "items"
    id = Column(Integer, primary_key=True, index=True)
    owner_vk_id = Column(BigInteger, ForeignKey("users.vk_id"), nullable=False)
    district_id = Column(Integer, ForeignKey("districts.id"), nullable=False)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=False)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    reward_type = Column(String(20), nullable=False)
    price_per_day = Column(Integer, default=0)
    reward_details = Column(Text, nullable=True)
    photos = Column(JSONB, default=list)
    status = Column(String(20), default="active")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    owner = relationship("User")
    district = relationship("District")
    category = relationship("Category")

    
class ItemUnavailability(Base):
    __tablename__ = "item_unavailability"
    id = Column(Integer, primary_key=True, index=True)
    item_id = Column(Integer, ForeignKey("items.id"), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)


class Booking(Base):
    __tablename__ = "bookings"
    id = Column(Integer, primary_key=True, index=True)
    item_id = Column(Integer, ForeignKey("items.id"), nullable=False)
    requester_vk_id = Column(BigInteger, ForeignKey("users.vk_id"), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    status = Column(String(20), default="pending")
    comment = Column(Text, nullable=True)
    rejection_reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    item = relationship("Item")
    requester = relationship("User")


class Favorite(Base):
    __tablename__ = "favorites"
    user_vk_id = Column(BigInteger, ForeignKey("users.vk_id"), primary_key=True)
    item_id = Column(Integer, ForeignKey("items.id"), primary_key=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Review(Base):
    __tablename__ = "reviews"
    id = Column(Integer, primary_key=True, index=True)
    booking_id = Column(Integer, ForeignKey("bookings.id"), nullable=False)
    reviewer_vk_id = Column(BigInteger, ForeignKey("users.vk_id"), nullable=False)
    target_user_vk_id = Column(BigInteger, ForeignKey("users.vk_id"), nullable=False)
    rating = Column(SmallInteger, nullable=False)
    text = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    reviewer = relationship("User", foreign_keys=[reviewer_vk_id])