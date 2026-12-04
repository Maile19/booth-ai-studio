
from pydantic import BaseModel, ConfigDict
from typing import List, Optional

class LoRATrainCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    category_slug: str
    base_model: str
    trigger_word: str
    reference_ids: List[str]

class LoRA(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    category_slug: str
    base_model: str
    trigger_word: str
    reference_ids: List[str]
    status: str
    is_active: bool
    weights_url: Optional[str] = None
