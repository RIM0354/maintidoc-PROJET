"""Sortie structurée de MaintiDoc, validée par Pydantic (cahier des charges V2, §7 et §8).

Le modèle doit répondre en JSON avec exactement ces champs. On vérifie ensuite que chaque citation
pointe vers un élément réellement récupéré (pas de page ou de figure inventée).
Aucun pourcentage de confiance : l'incertitude est décrite en mots dans `uncertainties`.
"""
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Status(str, Enum):
    answered = "answered"                    # réponse sourcée
    needs_clarification = "needs_clarification"  # photo ambiguë, équipement non précisé...
    abstained = "abstained"                  # pas de source, contradiction, risque


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str
    page: int = Field(ge=1)
    element_id: str


class MaintiDocOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Status
    answer: str = ""
    citations: list[Citation] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    clarification_question: str | None = None
    proposed_action: str | None = None

    @model_validator(mode="after")
    def _coherence(self):
        if self.status is Status.answered and not self.citations:
            raise ValueError("une réponse 'answered' doit citer au moins une source")
        if self.status is Status.needs_clarification and not self.clarification_question:
            raise ValueError("'needs_clarification' exige une clarification_question")
        return self


def invalid_citations(output: MaintiDocOutput, retrieved: list[dict]) -> list[Citation]:
    """Citations qui ne correspondent à aucun élément récupéré (même document, page et element_id)."""
    known = {(r["document_id"], r["page"], r["element_id"]) for r in retrieved}
    return [c for c in output.citations if (c.document_id, c.page, c.element_id) not in known]
