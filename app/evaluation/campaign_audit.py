"""Campaign configuration/access audit, never participant identities or contents."""
from datetime import datetime
from sqlalchemy import DateTime,ForeignKey,Integer,String,func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from app.core.database import Base


class CampaignAudit(Base):
    __tablename__='edc_campaign_audits'
    id:Mapped[int]=mapped_column(Integer,primary_key=True)
    campaign_id:Mapped[int]=mapped_column(ForeignKey('evaluation_campaigns.id',ondelete='RESTRICT'),nullable=False,index=True)
    operator_id:Mapped[int]=mapped_column(ForeignKey('users.id',ondelete='RESTRICT'),nullable=False)
    action:Mapped[str]=mapped_column(String(40),nullable=False)
    before:Mapped[dict]=mapped_column(JSONB,nullable=False)
    after:Mapped[dict]=mapped_column(JSONB,nullable=False)
    request_key:Mapped[str|None]=mapped_column(String(64),unique=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now(),nullable=False)
