
from pydantic import BaseModel, ConfigDict
from typing import Dict

class RabConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pricing: Dict[str, float]

class RabConfig(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    pricing: Dict[str, float]
