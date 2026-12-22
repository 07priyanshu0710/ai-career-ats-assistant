from datetime import datetime
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated, List, Literal, Optional, Dict, Any

class ContactSchema(BaseModel):
    email: Optional[str] = Field(default=None, description="The primary email address of the candidate, or null if not found")
    phone: Optional[str] = Field(default=None, description="The primary contact phone number, or null if not found")
    location: Optional[str] = Field(default=None, description="The city and state/country of residence, or null if not found")
    linkedin: Optional[str] = Field(default=None, description="URL of the candidate's LinkedIn profile, or null if not found")
    github: Optional[str] = Field(default=None, description="URL of the candidate's GitHub profile, or null if not found")
    website: Optional[str] = Field(default=None, description="URL of the candidate's portfolio or personal website, or null if not found")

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

class ProjectSchema(BaseModel):
    name: Optional[str] = Field(default=None, description="Project name, or null if not found")
    description: Optional[str] = Field(default=None, description="Summary of what was built and its impact, or null if not found")
    technologies: List[str] = Field(default_factory=list, description="Technologies or tools used in the project")
    url: Optional[str] = Field(default=None, description="Project repository or live URL, or null if not found")

class SkillsSchema(BaseModel):
    hard_skills: List[str] = Field(default_factory=list, description="List of technical skills, languages, frameworks, and databases")
    soft_skills: List[str] = Field(default_factory=list, description="List of interpersonal skills, leadership traits, and methodologies")

class ResumeSchema(BaseModel):
    name: Optional[str] = Field(default=None, description="Full legal name of the candidate, or null if not found")
    summary: Optional[str] = Field(default=None, description="Professional summary or objective statement, or null if not found")
    contact: ContactSchema = Field(default_factory=ContactSchema, description="Contact information details")
    education: List[EducationSchema] = Field(default_factory=list, description="Chronological education history")
    experience: List[ExperienceSchema] = Field(default_factory=list, description="Chronological work experience history")
    projects: List[ProjectSchema] = Field(default_factory=list, description="Notable technical or portfolio projects")
    certifications: List[str] = Field(default_factory=list, description="Professional certifications or licenses")
    skills: SkillsSchema = Field(default_factory=SkillsSchema, description="Categorized list of hard and soft skills")


class ResumeProfileUpdate(BaseModel):
    parsed_profile: ResumeSchema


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
    text_truncated: bool = False
    created_at: datetime


class ATSFeedbackResponse(BaseModel):
    score: float = Field(..., ge=0, le=100, description="Overall ATS score between 0 and 100")
    formatting_feedback: str = Field(..., description="Analysis of resume formatting, layout, structure, and readability")
    skills_feedback: str = Field(..., description="Analysis of resume skills density, categorization, and keywords")
    completeness_feedback: str = Field(..., description="Analysis of profile completeness (missing sections, dates, etc.)")
    suggestions: List[str] = Field(..., description="Actionable improvement suggestions for the candidate")
    deterministic_score: Optional[float] = Field(default=None, ge=0, le=100, description="Deterministic structure & parsability score")
    parsability_warnings: List[str] = Field(default_factory=list, description="Deterministic layout and parsability diagnostics")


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


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    history: List[ChatTurn] = Field(default_factory=list, max_length=12)


class ChatResponse(BaseModel):
    answer: str


class JDMatchRequest(BaseModel):
    job_description: str = Field(..., min_length=1, max_length=10000)


class JDMatchResponse(BaseModel):
    match_score: float
    evaluation_reasoning: str
    deterministic_score: Optional[float] = None
    matched_skills: List[str] = Field(default_factory=list)
    missing_keywords: List[str] = Field(default_factory=list)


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
    deterministic_score: Optional[float] = None
    matched_skills: List[str] = Field(default_factory=list)
    missing_keywords: List[str] = Field(default_factory=list)


class BatchJDMatchResponse(BaseModel):
    results: List[BatchJDMatchItem]


class JDMatchHistoryItem(BaseModel):
    id: int
    resume_id: int
    job_description_preview: str
    match_score: float
    deterministic_score: Optional[float] = None
    evaluation_reasoning: str
    matched_skills: List[str] = Field(default_factory=list)
    missing_keywords: List[str] = Field(default_factory=list)
    created_at: datetime


class TailoredBulletReplacement(BaseModel):
    original: str = Field(..., min_length=1, max_length=2000)
    rewritten: str = Field(..., min_length=1, max_length=2000)


class DocxExportRequest(BaseModel):
    tailored_bullets: List[TailoredBulletReplacement] = Field(default_factory=list, max_length=25)


class CoverLetterRequest(BaseModel):
    job_description: str = Field(..., min_length=1, max_length=10000)
    company_name: Optional[str] = Field(default=None, max_length=120)
    role_title: Optional[str] = Field(default=None, max_length=120)
    tone: Literal["professional", "enthusiastic", "concise"] = "professional"


class CoverLetterResponse(BaseModel):
    cover_letter: str


class InterviewPrepRequest(BaseModel):
    job_description: str = Field(..., min_length=1, max_length=10000)


class InterviewPrepQuestion(BaseModel):
    question: str
    category: str
    focus_skill: str
    star_outline: str


class InterviewPrepResponse(BaseModel):
    questions: List[InterviewPrepQuestion]
