from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.deps import get_db
from app.schemas import Topic
from app.security import current_user
from app.support.catalog import topics

router = APIRouter(tags=["topics"])


@router.get("/topics", response_model=list[Topic], dependencies=[Depends(current_user)])
def list_topics(db: Session = Depends(get_db)) -> list[Topic]:
    return topics(db)
