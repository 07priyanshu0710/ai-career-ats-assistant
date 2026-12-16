from datetime import datetime
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated, List, Optional, Dict, Any

class ContactSchema(BaseModel):
    email: Optional[str] = Field(default=None, description="The primary email address of the candidate, or null if not found")
    phone: Optional[str] = Field(default=None, description="The primary contact phone number, or null if not found")
    location: Optional[str] = Field(default=None, description="The city and state/country of residence, or null if not found")
    linkedin: Optional[str] = Field(default=None, description="URL of the candidate's LinkedIn profile, or null if not found")

class EducationSchema(BaseModel):
    degree: Optional[str] = Field(default=None, description="Degree obtained, or null if not found")
    major: Optional[str] = Field(default=None, description="Field of study or major, or null if not found")
    institution: Optional[str] = Field(default=None, description="Name of the university, college, or school, or null if not found")
    graduation_year: Optional[int] = Field(default=None, description="Year of graduation, or null if not found")

class ExperienceSchema(BaseModel):
    job_title: Optional[str] = Field(default=None, description="Designation or job title, or null if not found")
    company: Optional[str] = Field(default=None, description="Name of the employing company, or null if not found")
    start_date: Optional[str] = Field(default=None, description="Start date of employment (YYYY-MM), or null if not found")
    end_date: Optional[str] = Field(default=None, description="End date of employment (YYYY-MM or 'Present'), or null if not found")
    description: Optional[str] = Field(default=None, description="Summary of responsibilities and achievements, or null if not found")

class SkillsSchema(BaseModel):
    hard_skills: List[str] = Field(default_factory=list, description="List of technical skills, languages, frameworks, and databases")
    soft_skills: List[str] = Field(default_factory=list, description="List of interpersonal skills, leadership traits, and methodologies")

class ResumeSchema(BaseModel):
    name: Optional[str] = Field(default=None, description="Full legal name of the candidate, or null if not found")
    contact: ContactSchema = Field(default_factory=ContactSchema, description="Contact information details")
    education: List[EducationSchema] = Field(default_factory=list, description="Chronological education history")
    experience: List[ExperienceSchema] = Field(default_factory=list, description="Chronological work experience history")
    skills: SkillsSchema = Field(default_factory=SkillsSchema, description="Categorized list of hard and soft skills")


class ResumeSummary(BaseModel):
    id: int
    filename: Optional[str] = None
    candidate_name: Optional[str] = None
    created_at: datetime


class ResumeDetail(BaseModel):
    id: int
    filename: Optional[str] = None
    parsed_profile: Dict[str, Any] = Field(default_factory=dict)
    ats_feedback: Optional["ATSFeedbackResponse"] = None
    created_at: datetime


class ATSFeedbackResponse(BaseModel):
    score: float = Field(..., ge=0, le=100, description="Overall ATS score between 0 and 100")
    formatting_feedback: str = Field(..., description="Analysis of resume formatting, layout, structure, and readability")
    skills_feedback: str = Field(..., description="Analysis of resume skills density, categorization, and keywords")
    completeness_feedback: str = Field(..., description="Analysis of profile completeness (missing sections, dates, etc.)")
    suggestions: List[str] = Field(..., description="Actionable improvement suggestions for the candidate")


class BulletOptimizationRequest(BaseModel):
    bullet_point: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="The original resume bullet point to rephrase and optimize"
    )
    target_job_description: Optional[str] = Field(
        default=None,
        max_length=3000,
        description="Optional target job description to align keywords"
    )


class BulletVariation(BaseModel):
    type: str = Field(..., description="Category of optimization (e.g., 'Metric & Impact Focused', 'STAR Method', 'JD Keyword Aligned')")
    rewritten_bullet: str = Field(..., description="The optimized, high-impact rewritten bullet point text")
    improvement_explanation: str = Field(..., description="Brief explanation of why this variation is effective")


class BulletOptimizationResponse(BaseModel):
    original_bullet: str = Field(..., description="The original candidate bullet point")
    optimized_variations: List[BulletVariation] = Field(
        ...,
        min_length=3,
        max_length=3,
        description="Exactly 3 distinct optimized variations",
    )


class BatchBulletOptimizationRequest(BaseModel):
    bullet_points: List[Annotated[str, StringConstraints(max_length=2000)]] = Field(
        ...,
        min_length=1,
        max_length=10,
        description="Up to 10 resume bullet points to optimize in one API call",
    )
    target_job_description: Optional[str] = Field(
        default=None,
        max_length=3000,
        description="Optional target job description to align keywords across all bullets",
    )


class BatchBulletOptimizationResponse(BaseModel):
    results: List[BulletOptimizationResponse]


class ChatRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    answer: str


class JDMatchRequest(BaseModel):
    job_description: str = Field(..., min_length=1, max_length=10000)


class JDMatchResponse(BaseModel):
    match_score: float
    evaluation_reasoning: str


class BatchJDMatchRequest(BaseModel):
    job_descriptions: List[Annotated[str, StringConstraints(max_length=10000)]] = Field(
        ...,
        min_length=1,
        max_length=5,
        description="Up to 5 job descriptions to evaluate in a single API call",
    )


class BatchJDMatchItem(BaseModel):
    index: int
    job_description_preview: str
    match_score: float = Field(..., ge=0.0, le=100.0)
    evaluation_reasoning: str


class BatchJDMatchResponse(BaseModel):
    results: List[BatchJDMatchItem]
