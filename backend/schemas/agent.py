from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str = Field(min_length=16, max_length=64)


class ChatResponse(BaseModel):
    reply: str
    tool_events: list[dict] = Field(default_factory=list)
