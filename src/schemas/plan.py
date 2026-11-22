"""Schema for the LLM-generated research plan."""

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=160)]


class Plan(BaseModel):
    """Plan produced by the planner. ``steps`` is shown to the user; the query
    lists and focus points actually steer the research tool loop."""

    steps: list[Text] = Field(min_length=3, max_length=8)
    search_queries: list[Text] = Field(default_factory=list, max_length=3)  # overview
    item_a_queries: list[Text] = Field(default_factory=list, max_length=3)  # compare
    item_b_queries: list[Text] = Field(default_factory=list, max_length=3)  # compare
    focus_points: list[Text] = Field(default_factory=list, max_length=5)
