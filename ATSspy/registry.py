import json
from collections import Counter

from ATSspy.log import get_logger
from ATSspy.models import CompanyEntry, ENTRY_CLASSES

log = get_logger("registry")


def load_registry(path: str) -> list[CompanyEntry]:
    data = []
    with open(path, "r") as f:
        loaded = json.load(f)
        for entry in loaded:
            ats_type = entry.get("ats_type")
            cls = ENTRY_CLASSES[ats_type]
            data.append(cls(**entry))
    return data
