"""Pydantic schemas. The Gemini ones are used as strict response schemas."""
from typing import List, Optional

from pydantic import BaseModel, Field


class TeamMember(BaseModel):
    name: str = Field(description="Full name of the person")
    role: Optional[str] = Field(default=None, description="Job title, e.g. 'Co-founder & CEO'")
    linkedin_url: Optional[str] = Field(default=None, description="Profile URL, only if it appears in the input")
    source_url: Optional[str] = Field(default=None, description="Page where this person was found")


class PagePlan(BaseModel):
    """Which links the agent wants to open next."""
    urls: List[str]


class Extraction(BaseModel):
    """What we ask the LLM to read out of the website text.

    Emails and the confidence score are not here on purpose: they are
    handled in code so the model cannot make them up.
    """
    company_name: str
    company_overview: str = Field(description="Exactly two sentences on what the company does")
    target_audience_icp: str = Field(description="Who the product is built for, or 'Not found'")
    leadership_team: List[TeamMember]


class LeaderList(BaseModel):
    people: List[TeamMember]


class CompanyIntelligence(Extraction):
    """Final record saved for each company."""
    public_contact_emails: List[str] = Field(default_factory=list)
    data_confidence_score: float = Field(ge=0.0, le=1.0, default=0.0)
    evidence_urls: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
