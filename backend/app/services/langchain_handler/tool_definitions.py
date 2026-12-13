from pydantic import BaseModel, Field, model_validator
from typing import List, Optional

class SearchResearch(BaseModel):
    """
    Search uploaded papers for document evidence.

    Examples:
    - "what does this paper say about dropout"
    - "find sections about data augmentation"
    - "explain the methodology in paper X"
    """

    topic: List[str] = Field(description=(
        "Full natural-language retrieval queries, not keywords. "
        "Emit distinct facet queries in one call covering the aspects needed "
        "to answer — e.g. the claim, method/measurement, limitations or caveats, "
        "and contrary or related-work framing. "
        "Do not emit near-synonyms of the same sentence."))
    question: str = Field(description=(        
        "A minimally normalized version of the original question "
        "(e.g., resolving pronouns), without changing scope or intent."))

class CompareResearch(BaseModel):
    """
    Compare the uploaded papers in scope on one claim or question.
    Documents are already selected in the session; do not pass filenames.

    Use for agreement, conflict, or "does A contradict B on X".
    Not for summarizing one paper or gathering evidence from both without relating them.
    If Relations is None, or the evidence is inconclusive or not enough to answer the claim, call CompareResearch again with different facet queries.

    Examples:
    - "do these papers disagree on acute caffeine and working memory"
    - "does B corroborate A's dropout result"
    """

    topic: List[str] = Field(description=(
        "Full natural-language retrieval queries, not keywords. "
        "Emit distinct facet queries covering the claim to compare — "
        "e.g. the finding, how it was measured, and caveats. "
        "Do not emit near-synonyms of the same sentence."
    ))
    question: str = Field(description=(
        "A minimally normalized version of the original compare question "
        "(e.g., resolving pronouns), without changing scope or intent."
    ))

class AcceptSources(BaseModel):
    """
    Stop. Pass only source ids that bear on the original question.
    For a comparison, pass both source ids of each relation that bears on the claim.
    Omit a relation unless both passages bear on it.
    """

    ids: List[str] = Field(description=(
        "Source ids to keep. Omit ids that do not bear on the question. "
        "For a comparison, include both ids from each kept relation."
    ))


class FetchResearch(BaseModel):
    """
    OpenAlex keyword search API for finding research papers.
    This tool is for retrieving academic papers based on keyword queries. It returns structured metadata about relevant papers, title, authors, year, DOI, is_open_access, pdf_url. Use this when the user needs to find research literature on a specific topic or question.

    SEARCH CAPABILITIES:
    - Simple keywords: "machine learning drug discovery"
    - Boolean operators (MUST BE UPPERCASE): AND, OR, NOT
    Example: '("machine learning" OR AI) AND "drug discovery" NOT review'
    - Exact phrases: Use double quotes "deep learning"
    - Grouping: Use parentheses to control logic (term1 AND term2) OR term3
    - Default: Words without operators are treated as AND
    
    USAGE EXAMPLES:
    query='machine learning AND "drug discovery"'  # Both terms required
    query='(AI OR "machine learning") AND medicine NOT review'  # Complex boolean
    query='"deep learning" AND cancer'  # Exact phrase + keyword

    NOT SUPPORTED:
    - Wildcards (*, ?)
    - Fuzzy matching (~)
    - Semantic/meaning-based search (use keyword matching only)

    When called as a tool: map the user message to these parameters only. Call FetchResearch once; do not answer in prose.
    """
    
    query: Optional[str] = Field(
        default=None,
        description="The user's research query to find relevant academic papers. This should be a natural language question or topic (e.g., 'What are the latest advancements in CRISPR gene editing?')."
    )
    doi: Optional[str] = Field(
        default=None,
        description="Exact DOI to find a specific paper (e.g., '10.1038/nature12373')."
    )
    title: Optional[str] = Field(
        default=None,
        description="Exact paper title for specific lookup. Use when user mentions a specific paper."
    )
    authors: Optional[List[str]] = Field(
        default=None,
        description="List of author names to filter by (e.g., ['Jennifer Doudna', 'Emmanuelle Charpentier']). All authors must be present in the paper."
    )
    pmid: Optional[str] = Field(
        default=None,
        description="PubMed ID for specific paper lookup (e.g., '29456894')."
    )
    arxiv_id: Optional[str] = Field(
        default=None,
        description="arXiv ID for specific paper lookup (e.g., '2301.12345' or '2301.12345v2')."
    )
    cited_by_count: Optional[str] = Field(
        default=None,
        description=(
            "Omit unless the user asks. "
            "Same syntax as publication_year: '100' (exact), '>50', '<10', or '50-200'. "
        ),
    )
    count: int = Field(default=10, description="The number of research papers to return. Default is 10.")
    publication_year: Optional[str] = Field(
        default=">1950",
        description="Filter by year (e.g., '2023', '>2020', or '2020-2023'). Default is '>1950'."
    )
    is_oa: Optional[bool] = Field(
        default=True,
        description="Set to true to return only Open Access works. Default is True."
    )
    has_pdf: Optional[bool] = Field(
        default=True,
        description="Set to true to ensure the paper has a downloadable PDF. Default is True."
    )

    @model_validator(mode="after")
    def validate_search_params(self):
        if not any([self.query, self.doi, self.title, self.authors, self.pmid, self.arxiv_id]):
            raise ValueError(
                "At least one search parameter (query, doi, title, authors, pmid, or arxiv_id) must be provided."
            )
        if self.doi or self.pmid or self.arxiv_id:
            self.count = 1
        
        return self


def get_tool_schemas():
    return [
        SearchResearch,
    ]

