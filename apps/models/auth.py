from pydantic import BaseModel, Field


class OAuth2CodeRequest(BaseModel):
    code: str = Field(..., min_length=1)


class TicketLoginRequest(BaseModel):
    ticket: str = Field(..., min_length=1)


class OidcLoginRequest(BaseModel):
    code: str = Field(..., min_length=1)
    state: str = Field(..., min_length=1)
