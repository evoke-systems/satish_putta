from pydantic import BaseModel


class RegisterRequest(BaseModel):
    email: str
    display_name: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


class LoginUserResponse(BaseModel):
    id: str
    email: str
    full_name: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str
    user: LoginUserResponse


class UserResponse(BaseModel):
    id: str
    email: str
    display_name: str
