"""Shapes of the data that goes in and out of the API (validated by pydantic).

Note: no input schema has a business_id field. The shop always comes from the login token,
never from what the user sends, so nobody can write into another shop by changing a field.
"""

import uuid
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

ShopType = Literal["boutique", "mobile", "bakery_grocery", "other"]
# bcrypt only reads the first 72 bytes of a password, so we cap the length.
Password = Field(min_length=8, max_length=72)


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Password
    full_name: str = Field(min_length=1, max_length=100)
    business_name: str = Field(min_length=1, max_length=100)
    shop_type: ShopType
    city: str = Field(min_length=1, max_length=60)


class LoginIn(BaseModel):
    email: EmailStr
    password: str
    business_id: uuid.UUID | None = None  # only needed if you belong to more than one shop


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    business_id: uuid.UUID
    role: str


class MeOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    business_id: uuid.UUID
    business_name: str
    role: str


class ProductIn(BaseModel):
    sku: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    category: str = "general"
    unit: str = "piece"
    cost_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    sale_price: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    stock_qty: int = 0
    reorder_level: int = Field(default=0, ge=0)


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    category: str | None = None
    cost_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    sale_price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    stock_qty: int | None = None
    reorder_level: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class ProductOut(ProductIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    is_active: bool


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    city: str | None = Field(default=None, max_length=60)


class CustomerOut(CustomerIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class MemberIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=100)
    password: str = Password  # first password for a new staff login


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
