"""Attribute extraction engine with exact, multi-word, context-aware, and RapidFuzz matching."""

from __future__ import annotations

import html
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from rapidfuzz import fuzz, process

from .attribute_analyser import AttributeCandidate, AttributeDictionary, normalize_phrase
from .config import DEFAULT_STOPWORDS, ExtractionConfig
from .matching import values_match_with_synonyms

logger = logging.getLogger(__name__)

_SPECIFIC_TYPE_CODES: Set[str] = {
    "bed_type",
    "chair_type",
    "living_room_chair_type",
    "desk_type",
    "clock_type",
    "mattress_type",
}
_GENERIC_TYPE_CODES: Set[str] = {"ptype", "type_group"}

_TOKEN_RE = re.compile(r"\S+")
_EDGE_PUNCT_LEFT_RE = re.compile(r"^[(\[{,;:\"']+(?=[A-Za-z0-9])")
_EDGE_PUNCT_RIGHT_RE = re.compile(r"[)\]},;:]+$")
_TRAILING_DOT_RE = re.compile(r"\.+$")
_PURE_PUNCT_RE = re.compile(r"^[\W_]+$")
_PURE_NUM_RE = re.compile(r"^\d+(?:\.\d+)?$")
_SKU_TOKEN_RE = re.compile(r"^(?=.*[a-z])(?=.*\d)[a-z0-9-]+$")


@dataclass
class Token:
    """Single word/chunk extracted from a product name with character offsets."""

    raw: str
    clean: str
    norm: str
    start: int
    end: int
    is_stopword: bool


@dataclass
class ExtractedMatch:
    """An attribute matched at a specific left-to-right token position."""

    attribute_name: str
    attribute_code: str
    extracted_value: str
    canonical_option: str
    start_char: int
    end_char: int
    start_tok: int
    end_tok: int
    match_type: str  # "Exact", "Exact (Normalized)", "Reference", "Fuzzy"
    confidence: float
    is_ambiguous: bool = False
    competing_attributes: List[str] = field(default_factory=list)
    attribute_id: str = ""
    is_derived_alias: bool = False


@dataclass
class ExtractionResult:
    """Full structured extraction output for a single product row."""

    original_name: str
    ref_brand: str
    ref_category: str
    extracted_brand: str
    extracted_collection: str
    extracted_category: str
    matches: List[ExtractedMatch]
    attributes_dict: Dict[str, str]
    extracted_json: str
    unmatched_words: List[str]
    extraction_status: str  # "Complete", "Partial", "Needs Review", "Empty Name", "Error"
    confidence_score: float
    review_required: bool
    review_reasons: List[str]
    format_signature: str
    format_sequence: List[Tuple[str, str]]
    other_attributes_dict: Dict[str, str] = field(default_factory=dict)


def tokenize_product_name(text: str, stopwords: Set[str]) -> List[Token]:
    """Tokenize product name preserving dimension markers, abbreviations, and offsets."""
    tokens: List[Token] = []
    for m in _TOKEN_RE.finditer(text):
        raw = m.group(0)
        start, end = m.start(), m.end()

        # Trim surrounding brackets/commas/semicolons while preserving inch/foot quotes after digits (e.g. 7'3", 32")
        clean = _EDGE_PUNCT_RIGHT_RE.sub("", raw)
        clean = re.sub(r"^[(\[{,;:\"']+", "", clean)
        if clean.endswith(('"', "'")) and len(clean) >= 2 and not clean[-2].isdigit():
            clean = clean.rstrip("\"'")
        if clean.endswith("-") and len(clean) >= 2:
            clean = clean.rstrip("-")
        if clean.endswith(".") and clean.count(".") == 1 and len(clean) > 2:
            clean = _TRAILING_DOT_RE.sub("", clean)
        clean = clean.strip()

        if not clean or _PURE_PUNCT_RE.match(clean):
            continue

        norm = normalize_phrase(clean, hyphen_to_space=False)
        is_sw = norm in stopwords
        tokens.append(
            Token(
                raw=raw,
                clean=clean,
                norm=norm,
                start=start,
                end=end,
                is_stopword=is_sw,
            )
        )
    return tokens


def _split_hyphen_tokens(tokens: List[Token], stopwords: Set[str]) -> List[Token]:
    """Expand hyphen-delimited tokens (e.g. Twin-Twin, W-Trundle) when needed for fallback matching."""
    expanded: List[Token] = []
    for tok in tokens:
        if "-" in tok.clean and len(tok.clean) > 1:
            parts: List[Token] = []
            for pm in re.finditer(r"[^-]+", tok.clean):
                raw_seg = pm.group(0)
                part = raw_seg.strip()
                if not part:
                    continue
                lead = len(raw_seg) - len(raw_seg.lstrip())
                p_start = tok.start + pm.start() + lead
                p_end = p_start + len(part)
                norm = normalize_phrase(part, hyphen_to_space=False)
                parts.append(
                    Token(
                        raw=part,
                        clean=part,
                        norm=norm,
                        start=p_start,
                        end=p_end,
                        is_stopword=norm in stopwords,
                    )
                )
            if len(parts) > 1:
                expanded.extend(parts)
                continue
        expanded.append(tok)
    return expanded


def _split_slash_tokens(tokens: List[Token], stopwords: Set[str]) -> List[Token]:
    """Expand slash-delimited tokens (e.g. White/Gold) when needed for fallback matching."""
    expanded: List[Token] = []
    for tok in tokens:
        if "/" in tok.clean and len(tok.clean) > 1:
            parts = [p.strip() for p in tok.clean.split("/") if p.strip()]
            if len(parts) > 1:
                offset = tok.start
                for part in parts:
                    norm = normalize_phrase(part, hyphen_to_space=False)
                    expanded.append(
                        Token(
                            raw=part,
                            clean=part,
                            norm=norm,
                            start=offset,
                            end=offset + len(part),
                            is_stopword=norm in stopwords,
                        )
                    )
                    offset += len(part) + 1
                continue
        expanded.append(tok)
    return expanded


class ProductAttributeExtractor:
    """High-speed, context-aware attribute extractor using pre-built AttributeDictionary."""

    def __init__(self, attr_dict: AttributeDictionary, config: Optional[ExtractionConfig] = None) -> None:
        self.attr_dict = attr_dict
        self.config = config or ExtractionConfig()
        # Memoize fuzzy matches solely by normalized span for 10x faster batch processing
        self._fuzzy_cache: Dict[str, Optional[Tuple[str, float]]] = {}
        self._product_cache: Dict[Tuple[str, str, str, str], ExtractionResult] = {}
        self._brand_attr_ids: Set[str] = {
            c.attribute_id
            for cands in attr_dict.exact_lookup.values()
            for c in cands
            if c.attribute_code == "brand" and c.attribute_id
        }
        # Phrases that have a direct non-derived option outside collection_type globally
        # so derived suffix-stripped Collection aliases (e.g. "Storage" from "Storage Collection",
        # "Tufted" from "Tufted Collection") do not steal descriptive attribute words when scoped.
        self._direct_non_collection_norms: Set[str] = {
            norm
            for lookup in (attr_dict.exact_lookup, attr_dict.hyphen_lookup)
            for norm, cands in lookup.items()
            if any((not c.is_derived_alias) and c.attribute_code != "collection_type" for c in cands)
        }
        self._ignored_derived_norms: Set[str] = {
            normalize_phrase(w, hyphen_to_space=False)
            for w in (self.config.ignored_derived_words or ())
            if str(w or "").strip()
        } | {
            normalize_phrase(w, hyphen_to_space=True)
            for w in (self.config.ignored_derived_words or ())
            if str(w or "").strip()
        }
        self._ignored_derived_norms.discard("")

    def _category_boost(self, code: str, ref_cat_lower: str) -> float:
        """Compute category-informed contextual score adjustment."""
        if not ref_cat_lower:
            return 0.0

        boost = 0.0
        if any(k in ref_cat_lower for k in ("bed", "headboard", "nightstand", "dresser", "chest", "bedroom")):
            if code in {"bed_size_measure", "bed_size", "bed_type"}:
                boost += 35.0
            elif code in {"mattress_size", "pillow_size"}:
                boost -= 25.0
        if "mattress" in ref_cat_lower:
            if code.startswith("mattress_"):
                boost += 35.0
            elif code in {"bed_size_measure", "bed_size", "pillow_size"}:
                boost -= 20.0
        if "pillow" in ref_cat_lower:
            if code in {"pillow_size", "pillow_fill"}:
                boost += 35.0
            elif code in {"bed_size_measure", "bed_size", "mattress_size"}:
                boost -= 20.0
        if "rug" in ref_cat_lower:
            if code in {"rug_size", "color"}:
                boost += 30.0
            elif code == "material_type":
                boost -= 15.0
        if any(k in ref_cat_lower for k in ("chair", "stool", "recliner")):
            if code in {"chair_type", "living_room_chair_type", "chair_design", "back_style", "arm_style", "seat_material", "seat_height", "seat_plushness", "reclining_mechanism"}:
                boost += 25.0
        if "table" in ref_cat_lower or "desk" in ref_cat_lower:
            if code in {"table_top_shape", "table_base_style", "table_height"}:
                boost += 35.0
        if "desk" in ref_cat_lower and code == "desk_type":
            boost += 25.0
        if "clock" in ref_cat_lower and code == "clock_type":
            boost += 25.0
        if any(k in ref_cat_lower for k in ("sofa", "sectional", "loveseat", "couch", "bench", "ottoman")):
            if code in {"upholstery_material", "product_design", "orientation", "seating_capacity"}:
                boost += 20.0
        return boost

    @staticmethod
    def _attr_pct(c: AttributeCandidate, attr_priority_pcts: Optional[Dict[str, float]]) -> float:
        """Return category ATTRIBUTE ITEM % priority score for candidate (high to low)."""
        if not attr_priority_pcts:
            return 0.0
        return float(attr_priority_pcts.get(c.attribute_id, -1.0))

    @classmethod
    def _effective_cat_pct(
        cls,
        c: AttributeCandidate,
        pool: List[AttributeCandidate],
        attr_priority_pcts: Optional[Dict[str, float]],
    ) -> float:
        """
        Return ATTRIBUTE ITEM % priority, giving category-specific types (Bed Type, Chair Type, etc.)
        precedence over generic PType / Type Group when their percentages are virtually tied (<= 2.0%).
        """
        pct = cls._attr_pct(c, attr_priority_pcts)
        if not attr_priority_pcts or pct > 100.0:
            return pct
        if c.attribute_code in _SPECIFIC_TYPE_CODES:
            gen_pcts = [cls._attr_pct(g, attr_priority_pcts) for g in pool if g.attribute_code in _GENERIC_TYPE_CODES]
            if gen_pcts:
                max_gen = max(gen_pcts)
                if 0 <= max_gen <= 100.0 and abs(max_gen - pct) <= 2.0:
                    return max(pct, max_gen) + 0.01
        elif c.attribute_code == "ptype":
            tg_pcts = [cls._attr_pct(g, attr_priority_pcts) for g in pool if g.attribute_code == "type_group"]
            if tg_pcts:
                max_tg = max(tg_pcts)
                if 0 <= max_tg <= 100.0 and abs(max_tg - pct) <= 1.0:
                    return max(pct, max_tg) + 0.005
        return pct

    def _collapse_equivalent_candidates(
        self,
        candidates: List[AttributeCandidate],
        attr_priority_pcts: Optional[Dict[str, float]] = None,
    ) -> List[AttributeCandidate]:
        """Collapse candidates belonging to the same semantic group or identical label."""
        if len(candidates) <= 1:
            return candidates

        # Deduplicate identical attribute_name first (keep highest POSITION/ITEM %, static priority, direct over derived)
        by_label: Dict[str, AttributeCandidate] = {}
        for c in candidates:
            prev = by_label.get(c.attribute_name)
            key_c = (self._attr_pct(c, attr_priority_pcts), c.priority, not c.is_derived_alias)
            if prev is None or key_c > (self._attr_pct(prev, attr_priority_pcts), prev.priority, not prev.is_derived_alias):
                by_label[c.attribute_name] = c
        reduced = list(by_label.values())

        # Collapse configured equivalent attribute_code pairs (e.g., ptype vs type_group)
        for eq_group in self.attr_dict.equivalent_code_groups:
            members = [c for c in reduced if c.attribute_code in eq_group]
            if len(members) > 1:
                best = max(
                    members,
                    key=lambda c: (self._effective_cat_pct(c, members, attr_priority_pcts), c.priority, not c.is_derived_alias),
                )
                reduced = [c for c in reduced if c.attribute_code not in eq_group] + [best]

        return reduced

    def _disambiguate(
        self,
        candidates: List[AttributeCandidate],
        ref_brand_lower: str,
        ref_cat_lower: str,
        in_clause_active: bool,
        has_later_in_color: bool,
        has_adjacent_material: bool,
        collection_already_found: bool,
        span_norm: str,
        attr_priority_pcts: Optional[Dict[str, float]] = None,
    ) -> Tuple[AttributeCandidate, bool, List[str]]:
        """Score competing candidate attributes prioritizing ATTRIBUTE ITEM % high-to-low, then context."""
        # Prefer direct matches over derived aliases (e.g. stripped " Collection" suffix)
        direct = [c for c in candidates if not c.is_derived_alias]
        pool = direct if direct else candidates
        pool = self._collapse_equivalent_candidates(pool, attr_priority_pcts=attr_priority_pcts)

        if len(pool) == 1:
            return pool[0], False, []

        scored: List[Tuple[float, float, AttributeCandidate]] = []
        for c in pool:
            cat_pct = self._effective_cat_pct(c, pool, attr_priority_pcts)
            score = float(c.priority)

            # Reference brand exact boost
            if ref_brand_lower and c.attribute_code == "brand" and span_norm == ref_brand_lower:
                score += 60.0

            # Reference category context
            score += self._category_boost(c.attribute_code, ref_cat_lower)

            # Direct alignment between candidate value and XLSX reference category (e.g. "Mirror" in "Dresser Mirrors")
            if ref_cat_lower and c.attribute_code in {"ptype", "bed_type", "chair_type", "desk_type", "clock_type", "type_group"}:
                opt_l = c.canonical_option.lower()
                if opt_l in ref_cat_lower or f"{opt_l}s" in ref_cat_lower:
                    score += 45.0

            # Clause context: after "in" -> Color / Wood Tone / Material
            if in_clause_active:
                if c.attribute_code in {"color", "color_gen", "wood_tone"}:
                    score += 35.0
                elif c.attribute_code in {"material_type", "upholstery_material"}:
                    score += 15.0
                elif c.attribute_code == "collection_type":
                    score -= 40.0
            else:
                # Outside "in <Color>", true material words (Metal, Glass, Wood, Velvet, Fabric)
                # that aren't core generic colors should prefer Material over noisy Color entries.
                is_core_mat_not_gen_color = (
                    span_norm in self.attr_dict.material_norms
                    and span_norm not in self.attr_dict.generic_color_norms
                )
                if is_core_mat_not_gen_color:
                    if c.attribute_code in {"material_type", "upholstery_material", "frame_material", "seat_material", "material_group"}:
                        score += 22.0
                    elif c.attribute_code == "color":
                        score -= 15.0

                # Before "in <Color>", tokens like Velvet/Leather before Bed/Sofa are Material rather than Color
                if has_later_in_color and c.attribute_code in {"material_type", "upholstery_material", "material_group"}:
                    score += 22.0
                elif has_later_in_color and c.attribute_code in {"color", "color_gen"}:
                    score -= 12.0

                # If an adjacent Material exists (e.g. "Granite Upholstered Fabric"), Granite is Color
                if has_adjacent_material and c.attribute_code in {"color", "color_gen"}:
                    score += 18.0

            if collection_already_found and c.attribute_code == "collection_type":
                score -= 50.0

            scored.append((cat_pct, score, c))

        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        top_pct, top_score, top_cand = scored[0]
        second_pct, second_score, second_cand = scored[1]

        # Check if ambiguity remains unresolved (tied in ATTRIBUTE ITEM % and close context scores)
        is_ambiguous = False
        competing: List[str] = []
        same_pct_tier = abs(top_pct - second_pct) <= 1e-6
        if top_cand.attribute_name != second_cand.attribute_name and same_pct_tier and (top_score - second_score) <= 10.0:
            if self.config.ambiguous_handling in {"context_else_review", "flag_all"}:
                is_ambiguous = True
                competing = [c.attribute_name for p, s, c in scored if abs(top_pct - p) <= 1e-6 and (top_score - s) <= 10.0]
        elif self.config.ambiguous_handling == "flag_all":
            is_ambiguous = True
            competing = [c.attribute_name for _, _, c in scored]

        return top_cand, is_ambiguous, competing

    def _fuzzy_lookup_all(
        self,
        norm_span: str,
        ref_cat_lower: str,
        allowed_attr_ids: Optional[Set[str]] = None,
        attr_priority_pcts: Optional[Dict[str, float]] = None,
        exclude_attr_ids: Optional[Set[str]] = None,
    ) -> Optional[Tuple[List[AttributeCandidate], float]]:
        """Run length-windowed RapidFuzz matching returning all valid candidates ordered best-first."""
        if len(norm_span) < 4 or _PURE_NUM_RE.match(norm_span):
            return None
        # Skip alphanumeric SKU/model tokens (e.g. D9002DC-BL, EEI-3454-LBU, MRE22828) unless multi-word phrase
        if " " not in norm_span and _SKU_TOKEN_RE.match(norm_span):
            return None

        # Use stricter threshold for very short words (4-5 chars) to prevent noisy 1-char false hits
        effective_cutoff = max(self.config.fuzzy_threshold, 88.0) if len(norm_span) <= 5 else self.config.fuzzy_threshold

        def _pick_valid_candidates(matched_norm: str, score: float) -> Optional[Tuple[List[AttributeCandidate], float]]:
            cands = self.attr_dict.fuzzy_norm_to_candidates.get(matched_norm, [])
            if allowed_attr_ids is not None:
                cands = [c for c in cands if c.attribute_id in allowed_attr_ids]
            if exclude_attr_ids is not None:
                cands = [c for c in cands if c.attribute_id not in exclude_attr_ids]
            # Color (12k+ noisy options) and Brand (proper names) require >=93% to prevent false hits like Talisker->Palliser or Stand->Sand
            valid = [
                c
                for c in cands
                if (c.attribute_code != "color" or score >= 93.0)
                and (c.attribute_code != "brand" or score >= 93.0)
            ]
            if not valid:
                return None
            ordered = sorted(
                valid,
                key=lambda c: (
                    self._effective_cat_pct(c, valid, attr_priority_pcts),
                    c.priority + self._category_boost(c.attribute_code, ref_cat_lower),
                ),
                reverse=True,
            )
            return ordered, score

        if norm_span in self._fuzzy_cache:
            cached = self._fuzzy_cache[norm_span]
            if cached is None or cached[1] < effective_cutoff:
                return None
            return _pick_valid_candidates(cached[0], cached[1])

        target_len = len(norm_span)
        choices: List[str] = []
        len_pad = 2 if target_len <= 8 else 3
        for ln in range(max(4, target_len - len_pad), target_len + len_pad + 1):
            choices.extend(self.attr_dict.fuzzy_choices_by_len.get(ln, ()))

        if not choices:
            self._fuzzy_cache[norm_span] = None
            return None

        res = process.extractOne(
            norm_span,
            choices,
            scorer=fuzz.QRatio,
            score_cutoff=effective_cutoff,
        )
        if res is None:
            self._fuzzy_cache[norm_span] = None
            return None

        matched_norm, score, _ = res
        self._fuzzy_cache[norm_span] = (matched_norm, float(score))
        return _pick_valid_candidates(matched_norm, float(score))

    def _fuzzy_lookup(
        self,
        norm_span: str,
        ref_cat_lower: str,
        allowed_attr_ids: Optional[Set[str]] = None,
        attr_priority_pcts: Optional[Dict[str, float]] = None,
    ) -> Optional[Tuple[AttributeCandidate, float]]:
        """Run length-windowed RapidFuzz matching returning the top valid candidate."""
        res = self._fuzzy_lookup_all(norm_span, ref_cat_lower, allowed_attr_ids, attr_priority_pcts)
        if res is None:
            return None
        return res[0][0], res[1]

    def _find_exact_candidates(
        self,
        raw_span: str,
        ref_brand: str,
        ref_brand_lower: str,
        allowed_attr_ids: Optional[Set[str]] = None,
        exclude_attr_ids: Optional[Set[str]] = None,
    ) -> Tuple[List[AttributeCandidate], str]:
        """Lookup exact or punctuation-normalized candidates for an n-gram span."""

        def _filter(cands: Optional[List[AttributeCandidate]]) -> List[AttributeCandidate]:
            if not cands:
                return []
            out = list(cands)
            if allowed_attr_ids is not None:
                out = [c for c in out if c.attribute_id in allowed_attr_ids]
            if exclude_attr_ids is not None:
                out = [c for c in out if c.attribute_id not in exclude_attr_ids]
            return out

        norm = normalize_phrase(raw_span, hyphen_to_space=False)
        cands = _filter(self.attr_dict.exact_lookup.get(norm))
        if cands:
            return cands, "Exact"

        h_norm = normalize_phrase(raw_span, hyphen_to_space=True)
        if h_norm != norm:
            cands = _filter(self.attr_dict.exact_lookup.get(h_norm)) or _filter(self.attr_dict.hyphen_lookup.get(h_norm))
            if cands:
                return cands, "Exact (Normalized)"

        cands = _filter(self.attr_dict.hyphen_lookup.get(norm))
        if cands:
            return cands, "Exact (Normalized)"

        # Hyphen-removed lookup (e.g. "Bar-Stool" -> "Barstool")
        if "-" in norm:
            no_hyphen = norm.replace("-", "")
            if no_hyphen:
                nh_cands = _filter(self.attr_dict.exact_lookup.get(no_hyphen)) or _filter(
                    self.attr_dict.collapsed_lookup.get(no_hyphen)
                )
                if nh_cands:
                    return nh_cands, "Exact (Normalized)"

        # Space-collapsed compound product type lookup (e.g. "Night Stand" -> "Nightstand")
        if " " in norm:
            collapsed = norm.replace(" ", "")
            c_cands = _filter(self.attr_dict.collapsed_lookup.get(collapsed))
            if c_cands:
                return c_cands, "Exact (Normalized)"

        # If brand exists in XLSX reference but wasn't in CSV brand list, or matches leading prefix (e.g. "Loloi", "Global Furniture")
        brand_allowed = (
            (allowed_attr_ids is None or not self._brand_attr_ids or bool(self._brand_attr_ids & allowed_attr_ids))
            and (exclude_attr_ids is None or not (self._brand_attr_ids and self._brand_attr_ids.issubset(exclude_attr_ids)))
        )
        if ref_brand_lower and brand_allowed:
            brand_aid = next(iter(self._brand_attr_ids), "")
            if norm == ref_brand_lower:
                return [
                    AttributeCandidate(
                        attribute_name="Brand",
                        attribute_code="brand",
                        canonical_option=ref_brand,
                        attribute_id=brand_aid,
                        is_derived_alias=False,
                        priority=100,
                    )
                ], "Reference"
            brand_words = ref_brand_lower.split()
            brand_prefixes = {brand_words[0]}
            if len(brand_words) >= 3:
                brand_prefixes.add(" ".join(brand_words[:2]))
            if norm in brand_prefixes and len(norm) >= 4 and norm not in self.attr_dict.exact_lookup:
                return [
                    AttributeCandidate(
                        attribute_name="Brand",
                        attribute_code="brand",
                        canonical_option=ref_brand,
                        attribute_id=brand_aid,
                        is_derived_alias=False,
                        priority=95,
                    )
                ], "Reference"

        return [], ""

    def extract(
        self,
        product_name: Any,
        ref_brand: Any = "",
        ref_category: Any = "",
        allowed_attr_ids: Optional[Set[str]] = None,
        attr_priority_pcts: Optional[Dict[str, float]] = None,
        scope_key: str = "",
        single_value_attr_ids: Optional[Set[str]] = None,
        ref_specs: Optional[Dict[str, str]] = None,
        tolerate_attr_ids: Optional[Set[str]] = None,
    ) -> ExtractionResult:
        """Extract structured attributes and ordered format signature from a single product name."""
        raw_name = "" if product_name is None else str(product_name)
        if raw_name.lower() == "nan":
            raw_name = ""
        brand_str = "" if ref_brand is None or str(ref_brand).lower() == "nan" else str(ref_brand).strip()
        cat_str = "" if ref_category is None or str(ref_category).lower() == "nan" else str(ref_category).strip()

        ref_specs_low: Dict[str, str] = {}
        if ref_specs:
            for rk, rv in ref_specs.items():
                rks = str(rk or "").strip().lower()
                rvs = str(rv or "").strip()
                if rks and rvs and rvs.lower() not in {"nan", "none"}:
                    ref_specs_low[rks] = rvs

        pct_sig: Any = scope_key or (tuple(sorted(attr_priority_pcts.items())) if attr_priority_pcts else "")
        single_sig: Any = tuple(sorted(single_value_attr_ids)) if single_value_attr_ids else ()
        tol_sig: Any = tuple(sorted(tolerate_attr_ids)) if tolerate_attr_ids else ()
        specs_sig: Any = tuple(sorted(ref_specs_low.items())) if ref_specs_low else ()
        cache_key = (raw_name, brand_str, cat_str, pct_sig, single_sig, tol_sig, specs_sig)
        if cache_key in self._product_cache:
            return self._product_cache[cache_key]

        if not raw_name.strip():
            empty_res = ExtractionResult(
                original_name=raw_name,
                ref_brand=brand_str,
                ref_category=cat_str,
                extracted_brand=brand_str,
                extracted_collection="",
                extracted_category=cat_str,
                matches=[],
                attributes_dict={"Brand": brand_str} if (brand_str and self.config.include_ref_brand_in_json) else {},
                extracted_json=json.dumps({"Brand": brand_str} if (brand_str and self.config.include_ref_brand_in_json) else {}, ensure_ascii=False),
                unmatched_words=[],
                extraction_status="Empty Name",
                confidence_score=0.0,
                review_required=True,
                review_reasons=["Empty product name"],
                format_signature="(Empty)",
                format_sequence=[],
            )
            self._product_cache[cache_key] = empty_res
            return empty_res

        unescaped = html.unescape(raw_name)
        tokens = tokenize_product_name(unescaped, self.config.stopwords)
        if not tokens:
            res = self.extract("", brand_str, cat_str)
            self._product_cache[cache_key] = res
            return res

        if not brand_str and ref_specs_low.get("brand"):
            brand_str = ref_specs_low["brand"]
        ref_brand_lower = normalize_phrase(brand_str) if brand_str else ""
        ref_cat_lower = cat_str.lower()

        # Stage 1 & 2: Exact matching (Mapped first by POSITION, then Not-Mapped) across n-grams max_n..1
        n_tok = len(tokens)
        max_n = min(n_tok, self.attr_dict.max_ngram_tokens)
        claimed = [False] * n_tok
        # Tuple: (i, j, span_clean, cands, m_type, conf, is_unapproved)
        raw_spans: List[Tuple[int, int, str, List[AttributeCandidate], str, float, bool]] = []

        # Track whether a prepositional "in <something>" appears near the end for context disambiguation
        in_positions = [idx for idx, t in enumerate(tokens) if t.norm == "in"]
        first_in_idx = in_positions[0] if in_positions else n_tok

        def _passes_exact_guards(cands: List[AttributeCandidate], span_len: int, i: int, span_clean: str) -> List[AttributeCandidate]:
            if not cands:
                return []
            in_prep_tail = any(tokens[k].norm in {"in", "with"} for k in range(max(0, i - 1), i))
            if all(c.is_derived_alias for c in cands):
                if i > first_in_idx or in_prep_tail:
                    return []
                if span_len == 1 and _PURE_NUM_RE.match(tokens[i].norm):
                    return []
                span_norm_chk = normalize_phrase(span_clean, hyphen_to_space=False)
                span_hnorm_chk = normalize_phrase(span_clean, hyphen_to_space=True)
                if (
                    span_norm_chk in self._direct_non_collection_norms
                    or span_hnorm_chk in self._direct_non_collection_norms
                    or span_norm_chk in self._ignored_derived_norms
                    or span_hnorm_chk in self._ignored_derived_norms
                ):
                    return []
            if span_len == 1 and tokens[i].norm in {"light", "lights"} and i > 0 and _PURE_NUM_RE.match(tokens[i - 1].norm):
                cands = [c for c in cands if c.attribute_code not in {"color", "color_gen"}]
            return cands

        def _lookup_longest_at(i: int, is_unapproved: bool, min_len: int = 1) -> Tuple[int, List[AttributeCandidate], str]:
            if tokens[i].is_stopword:
                return 0, [], ""
            hi_len = min(max_n, n_tok - i)
            for span_len in range(hi_len, min_len - 1, -1):
                j = i + span_len
                if any(claimed[i:j]):
                    continue
                if span_len > 1 and tokens[j - 1].is_stopword:
                    continue
                span_clean = " ".join(t.clean for t in tokens[i:j])
                excl = (allowed_attr_ids | self._brand_attr_ids) if is_unapproved else self._brand_attr_ids
                cands, m_type = self._find_exact_candidates(
                    span_clean,
                    brand_str,
                    ref_brand_lower,
                    allowed_attr_ids=None if is_unapproved else allowed_attr_ids,
                    exclude_attr_ids=excl,
                )
                cands = _passes_exact_guards(cands, span_len, i, span_clean)
                if cands:
                    return span_len, cands, m_type
            return 0, [], ""

        # Stage 0: Reference-Brand-First pre-pass.
        # Claim the product's own reference brand (ref_brand) before longest-gram matching
        # so compound options like "<Brand> <Collection>" (e.g. "ACME Madison Collection")
        # do not swallow the Brand token into Collection or another attribute.
        brand_allowed_for_cat = (
            allowed_attr_ids is None
            or not self._brand_attr_ids
            or bool(self._brand_attr_ids & allowed_attr_ids)
        )
        if ref_brand_lower and brand_allowed_for_cat:
            ref_brand_words = ref_brand_lower.split()
            ref_brand_prefixes = {ref_brand_words[0]} if ref_brand_words else set()
            if len(ref_brand_words) >= 3:
                ref_brand_prefixes.add(" ".join(ref_brand_words[:2]))
            ref_brand_collapsed = ref_brand_lower.replace(" ", "")
            max_brand_n = min(max(len(ref_brand_words), 1), n_tok)
            brand_aid = next(iter(self._brand_attr_ids), "")
            brand_claimed = False
            for bi in range(n_tok):
                if brand_claimed:
                    break
                if claimed[bi] or tokens[bi].is_stopword:
                    continue
                for b_len in range(min(max_brand_n, n_tok - bi), 0, -1):
                    bj = bi + b_len
                    if any(claimed[bi:bj]):
                        continue
                    if b_len > 1 and tokens[bj - 1].is_stopword:
                        continue
                    b_span_clean = " ".join(t.clean for t in tokens[bi:bj])
                    b_norm = normalize_phrase(b_span_clean)
                    if not b_norm:
                        continue
                    is_exact_ref = (
                        b_norm == ref_brand_lower
                        or (len(ref_brand_collapsed) >= 4 and b_norm.replace(" ", "") == ref_brand_collapsed)
                    )
                    existing_brand_cands = [
                        c for c in self.attr_dict.exact_lookup.get(b_norm, [])
                        if c.attribute_code == "brand" or c.attribute_name.lower() == "brand"
                    ]
                    is_prefix_ref = (
                        b_norm in ref_brand_prefixes
                        and len(b_norm) >= 4
                        and (bool(existing_brand_cands) or b_norm not in self.attr_dict.exact_lookup)
                    )
                    if is_exact_ref or is_prefix_ref:
                        if existing_brand_cands:
                            chosen_cands = existing_brand_cands
                            m_type_brand = "Exact"
                        else:
                            chosen_cands = [
                                AttributeCandidate(
                                    attribute_name="Brand",
                                    attribute_code="brand",
                                    canonical_option=brand_str,
                                    attribute_id=brand_aid,
                                    is_derived_alias=False,
                                    priority=100 if is_exact_ref else 95,
                                )
                            ]
                            m_type_brand = "Reference"
                        for bk in range(bi, bj):
                            claimed[bk] = True
                        raw_spans.append((bi, bj, b_span_clean, chosen_cands, m_type_brand, 100.0, False))
                        brand_claimed = True
                        break

        # Scan left-to-right picking the longest exact match starting at each unclaimed token:
        # Mapped first, with strictly longer Not-Mapped phrases (e.g. "Slat Back" over "Slat") taking precedence.
        i = 0
        while i < n_tok:
            if claimed[i]:
                i += 1
                continue
            m_len, m_cands, m_mtype = _lookup_longest_at(i, is_unapproved=False, min_len=1)
            u_len = 0
            u_cands: List[AttributeCandidate] = []
            u_mtype = ""
            if allowed_attr_ids is not None:
                u_len, u_cands, u_mtype = _lookup_longest_at(i, is_unapproved=True, min_len=m_len + 1)
            if u_len > m_len:
                j = i + u_len
                for k in range(i, j):
                    claimed[k] = True
                raw_spans.append((i, j, " ".join(t.clean for t in tokens[i:j]), u_cands, u_mtype, 100.0, True))
                i = j
            elif m_len > 0:
                j = i + m_len
                for k in range(i, j):
                    claimed[k] = True
                raw_spans.append((i, j, " ".join(t.clean for t in tokens[i:j]), m_cands, m_mtype, 100.0, False))
                i = j
            else:
                i += 1

        raw_spans.sort(key=lambda sp: sp[0])

        # Stage 3: Partial matching (Slash '/' and Hyphen '-' splits) on remaining unclaimed tokens
        # Tuple: (i, j, s_clean, cands, m_type, conf, s_char, e_char, is_unapproved)
        slash_matches: List[Tuple[int, int, str, List[AttributeCandidate], str, float, int, int, bool]] = []
        extra_unmatched_from_slash: List[Tuple[int, str]] = []

        def _match_subtoken(sub: Token) -> Tuple[List[AttributeCandidate], str, float, bool]:
            # Mapped exact -> Not-Mapped exact -> Mapped fuzzy -> Not-Mapped fuzzy (Brand excluded; handled in Stage 0 only)
            b_excl = self._brand_attr_ids
            cands, m_type = self._find_exact_candidates(
                sub.clean, brand_str, ref_brand_lower, allowed_attr_ids, exclude_attr_ids=b_excl
            )
            if cands:
                return cands, m_type, 100.0, False
            if allowed_attr_ids is not None:
                ucands, um_type = self._find_exact_candidates(
                    sub.clean, brand_str, ref_brand_lower, allowed_attr_ids=None, exclude_attr_ids=allowed_attr_ids | b_excl
                )
                if ucands:
                    return ucands, um_type, 100.0, True
            if self.config.enable_fuzzy:
                f_res = self._fuzzy_lookup_all(
                    sub.norm, ref_cat_lower, allowed_attr_ids, attr_priority_pcts, exclude_attr_ids=b_excl
                )
                if f_res is not None:
                    return f_res[0], "Fuzzy", f_res[1], False
                if allowed_attr_ids is not None:
                    uf_res = self._fuzzy_lookup_all(
                        sub.norm, ref_cat_lower, allowed_attr_ids=None, attr_priority_pcts=None, exclude_attr_ids=allowed_attr_ids | b_excl
                    )
                    if uf_res is not None:
                        return uf_res[0], "Fuzzy", uf_res[1], True
            return [], "", 0.0, False

        for idx, tok in enumerate(tokens):
            if claimed[idx] or "/" not in tok.clean:
                continue
            sub_toks = _split_slash_tokens([tok], self.config.stopwords)
            if len(sub_toks) <= 1:
                continue
            claimed[idx] = True
            for sub in sub_toks:
                if sub.is_stopword:
                    continue
                scands, sm_type, s_conf, s_unapp = _match_subtoken(sub)
                if scands:
                    slash_matches.append((idx, idx + 1, sub.clean, scands, sm_type, s_conf, sub.start, sub.end, s_unapp))
                else:
                    extra_unmatched_from_slash.append((sub.start, sub.clean))

        for idx, tok in enumerate(tokens):
            if claimed[idx] or "-" not in tok.clean:
                continue
            if _SKU_TOKEN_RE.match(tok.norm):
                continue
            sub_toks = _split_hyphen_tokens([tok], self.config.stopwords)
            if len(sub_toks) <= 1:
                continue
            sub_hits: List[Tuple[int, int, str, List[AttributeCandidate], str, float, int, int, bool]] = []
            sub_unmatched: List[Tuple[int, str]] = []
            for sub in sub_toks:
                if sub.is_stopword:
                    continue
                scands, sm_type, s_conf, s_unapp = _match_subtoken(sub)
                if scands:
                    sub_hits.append((idx, idx + 1, sub.clean, scands, sm_type, s_conf, sub.start, sub.end, s_unapp))
                elif len(sub.clean) >= 2:
                    sub_unmatched.append((sub.start, sub.clean))
            if sub_hits:
                claimed[idx] = True
                slash_matches.extend(sub_hits)
                extra_unmatched_from_slash.extend(sub_unmatched)

        # Stage 4: Fuzzy matching on remaining unclaimed non-stopword tokens (Mapped first, then Not-Mapped)
        if self.config.enable_fuzzy:
            def _run_fuzzy_pass(is_unapproved: bool) -> None:
                a_ids = None if is_unapproved else allowed_attr_ids
                e_ids = (allowed_attr_ids | self._brand_attr_ids) if is_unapproved else self._brand_attr_ids
                p_pcts = None if is_unapproved else attr_priority_pcts
                # 2-word fuzzy bridge first (e.g. "Two Drawer" -> "Two Drawers"), then 1-word fuzzy
                for span_len in (2, 1):
                    i = 0
                    while i <= n_tok - span_len:
                        j = i + span_len
                        if any(claimed[i:j]):
                            i += 1
                            continue
                        if tokens[i].is_stopword or tokens[j - 1].is_stopword:
                            i += 1
                            continue
                        if span_len == 1 and tokens[i].norm in {"light", "lights"} and i > 0 and _PURE_NUM_RE.match(tokens[i - 1].norm):
                            i += 1
                            continue
                        span_clean = " ".join(t.clean for t in tokens[i:j])
                        span_norm = normalize_phrase(span_clean, hyphen_to_space=True)
                        f_res = self._fuzzy_lookup_all(span_norm, ref_cat_lower, a_ids, p_pcts, exclude_attr_ids=e_ids)
                        if f_res is not None:
                            fcands, f_score = f_res
                            for k in range(i, j):
                                claimed[k] = True
                            raw_spans.append((i, j, span_clean, fcands, "Fuzzy", f_score, is_unapproved))
                            i = j
                        else:
                            i += 1

            _run_fuzzy_pass(is_unapproved=False)
            if allowed_attr_ids is not None:
                _run_fuzzy_pass(is_unapproved=True)

        # Sort all matched spans strictly left-to-right by character position
        all_items: List[Tuple[int, int, int, int, str, List[AttributeCandidate], str, float, bool]] = []
        for i, j, s_clean, cands, m_type, conf, is_unapp in raw_spans:
            all_items.append((tokens[i].start, tokens[j - 1].end, i, j, s_clean, cands, m_type, conf, is_unapp))
        for i, j, s_clean, cands, m_type, conf, s_char, e_char, is_unapp in slash_matches:
            all_items.append((s_char, e_char, i, j, s_clean, cands, m_type, conf, is_unapp))
        all_items.sort(key=lambda x: (x[0], x[1]))

        # Contextual metadata across spans for disambiguation
        has_later_in_color = any(
            item[2] > first_in_idx
            and any(c.attribute_code in {"color", "color_gen"} for c in item[5])
            for item in all_items
            if not item[8]
        )

        # Pass 3A: Provisional Mapped assignment in POSITION priority order (without immediate ALLOW SINGLE lock-out)
        # so multi-candidate ALLOW SINGLE=1 conflicts can be resolved cleanly against 1SB Data before cascading.
        unapproved_items: List[Tuple[int, int, int, int, str, List[AttributeCandidate], str, float]] = []
        prov_items: List[Dict[str, Any]] = []
        collections_matched = 0
        past_collection_zone = False
        review_reasons: List[str] = []

        _post_coll_codes = {
            "ptype",
            "type_group",
            "bed_type",
            "chair_type",
            "living_room_chair_type",
            "desk_type",
            "clock_type",
            "size",
            "rug_size",
            "bed_size_measure",
            "bed_size",
            "piece_set",
            "number_of_drawers",
            "material_type",
            "upholstery_material",
            "frame_material",
            "material_group",
            "table_top_shape",
            "color",
            "color_gen",
            "product_design",
        }

        def _spec_lookup(attr_name: str, attr_code: str = "") -> str:
            if not ref_specs_low:
                return ""
            an_l = attr_name.strip().lower()
            v = ref_specs_low.get(an_l, "")
            if not v and (an_l == "ptype" or attr_code == "ptype"):
                v = ref_specs_low.get("product type", "")
            elif not v and an_l == "product type":
                v = ref_specs_low.get("ptype", "")
            return v

        def _filter_cascade_cands(raw_cands: List[AttributeCandidate], s_clean_val: str, blocked_single_keys: Set[str]) -> List[AttributeCandidate]:
            out_c: List[AttributeCandidate] = []
            s_n1 = normalize_phrase(s_clean_val, hyphen_to_space=False)
            s_n2 = normalize_phrase(s_clean_val, hyphen_to_space=True)
            is_direct_non_coll = (s_n1 in self._direct_non_collection_norms) or (s_n2 in self._direct_non_collection_norms)
            is_ign_der = (s_n1 in self._ignored_derived_norms) or (s_n2 in self._ignored_derived_norms)
            for c in raw_cands:
                sk = c.attribute_id or c.attribute_name.lower()
                if sk in blocked_single_keys:
                    continue
                if c.is_derived_alias and c.attribute_code == "collection_type" and (is_direct_non_coll or is_ign_der):
                    continue
                out_c.append(c)
            return out_c

        for item_idx, (s_char, e_char, i, j, s_clean, cands, m_type, conf, is_unapp) in enumerate(all_items):
            if is_unapp:
                unapproved_items.append((s_char, e_char, i, j, s_clean, cands, m_type, conf))
                continue

            # When ALLOW SINGLE is not governing Collection, preserve existing derived Collection zone guard
            coll_single_managed = bool(
                single_value_attr_ids
                and any(c.attribute_code == "collection_type" and c.attribute_id in single_value_attr_ids for c in cands)
            )
            if not coll_single_managed and (
                collections_matched >= self.config.max_collections_per_product or (collections_matched > 0 and past_collection_zone)
            ):
                non_derived_coll = [c for c in cands if not (c.is_derived_alias and c.attribute_code == "collection_type")]
                if not non_derived_coll:
                    for k in range(i, j):
                        claimed[k] = False
                    continue
                cands = non_derived_coll

            span_norm = normalize_phrase(s_clean)
            in_clause_active = i > first_in_idx
            has_adj_mat = False
            for adj_offset in (-1, 1):
                adj_i = item_idx + adj_offset
                if 0 <= adj_i < len(all_items):
                    adj_cands = all_items[adj_i][5]
                    if any(c.attribute_code in {"material_type", "upholstery_material"} and not c.is_derived_alias for c in adj_cands):
                        has_adj_mat = True

            chosen, is_ambig, competing = self._disambiguate(
                candidates=cands,
                ref_brand_lower=ref_brand_lower,
                ref_cat_lower=ref_cat_lower,
                in_clause_active=in_clause_active,
                has_later_in_color=has_later_in_color,
                has_adjacent_material=has_adj_mat,
                collection_already_found=(not coll_single_managed and collections_matched > 0),
                span_norm=span_norm,
                attr_priority_pcts=attr_priority_pcts,
            )

            if chosen.attribute_code == "collection_type" or chosen.attribute_name.lower() == "collection":
                collections_matched += 1
            elif chosen.attribute_code in _post_coll_codes:
                past_collection_zone = True

            prov_items.append(
                {
                    "item_idx": item_idx,
                    "s_char": s_char,
                    "e_char": e_char,
                    "i": i,
                    "j": j,
                    "s_clean": s_clean,
                    "span_norm": span_norm,
                    "m_type": m_type,
                    "conf": conf,
                    "orig_cands": list(cands),
                    "chosen": chosen,
                    "is_ambig": is_ambig,
                    "competing": competing,
                    "in_clause_active": in_clause_active,
                    "has_adj_mat": has_adj_mat,
                }
            )

        # Pass 3B: Iteratively resolve ALLOW SINGLE=1 attributes holding >1 distinct candidate values against 1SB Data,
        # cascading rejected values to remaining attributes until every ALLOW SINGLE=1 attribute has at most 1 value.
        canon_by_label = self.attr_dict.canon_by_label
        locked_single_keys: Set[str] = set()
        if single_value_attr_ids:
            max_iters = len(prov_items) + 10
            for _iter in range(max_iters):
                by_single_key: Dict[str, List[Dict[str, Any]]] = {}
                for it in prov_items:
                    c = it["chosen"]
                    if c.attribute_id in single_value_attr_ids:
                        sk = c.attribute_id or c.attribute_name.lower()
                        by_single_key.setdefault(sk, []).append(it)

                conflict_key: Optional[str] = None
                best_conflict_prio = float("-inf")
                for sk, sk_items in by_single_key.items():
                    distinct_norms = list(dict.fromkeys(it["span_norm"] for it in sk_items))
                    if len(distinct_norms) > 1:
                        prio_v = self._attr_pct(sk_items[0]["chosen"], attr_priority_pcts) if attr_priority_pcts else float(sk_items[0]["chosen"].priority)
                        if prio_v > best_conflict_prio:
                            best_conflict_prio = prio_v
                            conflict_key = sk
                if conflict_key is None:
                    break

                locked_single_keys.add(conflict_key)
                sk_items = by_single_key[conflict_key]
                rep_c = sk_items[0]["chosen"]
                spec_val = _spec_lookup(rep_c.attribute_name, rep_c.attribute_code)
                is_tol = bool(tolerate_attr_ids and rep_c.attribute_id in tolerate_attr_ids)

                win_norm: Optional[str] = None
                if spec_val:
                    for it in sk_items:
                        if values_match_with_synonyms(
                            it["s_clean"], spec_val, rep_c.attribute_name, canon_by_label, tolerate=is_tol
                        ):
                            win_norm = it["span_norm"]
                            break
                # Fallback when none matched 1SB Data (or no 1SB Data): keep the first value assigned
                if win_norm is None:
                    win_norm = sk_items[0]["span_norm"]

                rejected = [it for it in sk_items if it["span_norm"] != win_norm]
                to_remove_ids: Set[int] = set()
                for rej in rejected:
                    rem_cands = _filter_cascade_cands(rej["orig_cands"], rej["s_clean"], locked_single_keys)
                    if rem_cands:
                        new_chosen, new_ambig, new_comp = self._disambiguate(
                            candidates=rem_cands,
                            ref_brand_lower=ref_brand_lower,
                            ref_cat_lower=ref_cat_lower,
                            in_clause_active=rej["in_clause_active"],
                            has_later_in_color=has_later_in_color,
                            has_adjacent_material=rej["has_adj_mat"],
                            collection_already_found=False,
                            span_norm=rej["span_norm"],
                            attr_priority_pcts=attr_priority_pcts,
                        )
                        rej["chosen"] = new_chosen
                        rej["is_ambig"] = new_ambig
                        rej["competing"] = new_comp
                    else:
                        to_remove_ids.add(id(rej))
                        fb_cands: List[AttributeCandidate] = []
                        fb_mtype = ""
                        fb_conf = rej["conf"]
                        if allowed_attr_ids is not None:
                            fb_cands, fb_mtype = self._find_exact_candidates(
                                rej["s_clean"], brand_str, ref_brand_lower, allowed_attr_ids=None, exclude_attr_ids=allowed_attr_ids
                            )
                            fb_conf = 100.0
                            if not fb_cands and self.config.enable_fuzzy:
                                fb_res = self._fuzzy_lookup_all(
                                    normalize_phrase(rej["s_clean"], hyphen_to_space=True),
                                    ref_cat_lower,
                                    allowed_attr_ids=None,
                                    attr_priority_pcts=None,
                                    exclude_attr_ids=allowed_attr_ids,
                                )
                                if fb_res is not None:
                                    fb_cands, fb_conf = fb_res
                                    fb_mtype = "Fuzzy"
                        if fb_cands:
                            unapproved_items.append(
                                (rej["s_char"], rej["e_char"], rej["i"], rej["j"], rej["s_clean"], fb_cands, fb_mtype, fb_conf)
                            )
                        else:
                            for k in range(rej["i"], rej["j"]):
                                claimed[k] = False

                if to_remove_ids:
                    prov_items = [it for it in prov_items if id(it) not in to_remove_ids]

        # Pass 3C: Special case for Material -> Color runtime fallback:
        # When Material holds 1 value that does NOT match 1SB Material (or no 1SB Material), check 1SB Color:
        # only move to Color if it matches 1SB Color AND Color does not already hold a value matching 1SB Color.
        if ref_specs_low:
            mat_items = [
                it for it in prov_items
                if it["chosen"].attribute_code == "material_type" or it["chosen"].attribute_name.strip().lower() == "material"
            ]
            distinct_mat_norms = list(dict.fromkeys(it["span_norm"] for it in mat_items))
            if len(distinct_mat_norms) == 1 and mat_items:
                mat_it = mat_items[0]
                mat_c = mat_it["chosen"]
                mat_tol = bool(tolerate_attr_ids and mat_c.attribute_id in tolerate_attr_ids)
                sb_mat = _spec_lookup("Material", "material_type")
                mat_matches_sb = bool(sb_mat) and values_match_with_synonyms(
                    mat_it["s_clean"], sb_mat, "Material", canon_by_label, tolerate=mat_tol
                )
                if not mat_matches_sb:
                    sb_color = _spec_lookup("Color", "color")
                    if sb_color:
                        color_ids = self.attr_dict.label_to_ids.get("color", set())
                        color_tol = bool(tolerate_attr_ids and color_ids and bool(tolerate_attr_ids & color_ids))
                        color_items = [
                            it for it in prov_items
                            if it["chosen"].attribute_code in {"color", "color_gen"} or it["chosen"].attribute_name.strip().lower() == "color"
                        ]
                        color_already_matched = any(
                            values_match_with_synonyms(cit["s_clean"], sb_color, "Color", canon_by_label, tolerate=color_tol)
                            for cit in color_items
                        )
                        if not color_already_matched and values_match_with_synonyms(
                            mat_it["s_clean"], sb_color, "Color", canon_by_label, tolerate=color_tol
                        ):
                            cand_color = next(
                                (c for c in mat_it["orig_cands"] if c.attribute_code in {"color", "color_gen"} or c.attribute_name.strip().lower() == "color"),
                                None,
                            )
                            color_aid = next(iter(color_ids), "") if color_ids else "221"
                            if cand_color is None:
                                cand_color = AttributeCandidate(
                                    attribute_name="Color",
                                    attribute_code="color",
                                    canonical_option=mat_it["s_clean"],
                                    attribute_id=color_aid,
                                    is_derived_alias=False,
                                    priority=self.config.attribute_priority.get("color", 80),
                                )
                            color_allowed = allowed_attr_ids is None or (color_ids and bool(color_ids & allowed_attr_ids)) or (cand_color.attribute_id in allowed_attr_ids)
                            moved_ids: Set[int] = set()
                            for mit in mat_items:
                                if color_allowed:
                                    mit["chosen"] = cand_color
                                    mit["is_ambig"] = False
                                    mit["competing"] = []
                                else:
                                    moved_ids.add(id(mit))
                                    unapproved_items.append(
                                        (mit["s_char"], mit["e_char"], mit["i"], mit["j"], mit["s_clean"], [cand_color], mit["m_type"], mit["conf"])
                                    )
                            if moved_ids:
                                prov_items = [it for it in prov_items if id(it) not in moved_ids]

        # Build final ExtractedMatch objects from resolved provisional Mapped items
        matches: List[ExtractedMatch] = []
        for it in prov_items:
            s_char, e_char = it["s_char"], it["e_char"]
            s_clean = it["s_clean"]
            i, j = it["i"], it["j"]
            m_type, conf = it["m_type"], it["conf"]
            chosen = it["chosen"]
            is_ambig, competing = it["is_ambig"], it["competing"]

            if m_type == "Fuzzy" and "-" in s_clean:
                canon_low = chosen.canonical_option.strip().lower()
                canon_words = set(re.findall(r"[a-z0-9]+", canon_low))
                best_part: Optional[Tuple[int, int, str]] = None
                for pm in re.finditer(r"[^-]+", s_clean):
                    raw_seg = pm.group(0)
                    part_raw = raw_seg.strip()
                    part_low = part_raw.lower()
                    if not part_low:
                        continue
                    lead = len(raw_seg) - len(raw_seg.lstrip())
                    p_s = pm.start() + lead
                    p_e = p_s + len(part_raw)
                    if part_low == canon_low:
                        best_part = (p_s, p_e, part_raw)
                        break
                    if len(part_low) >= 3 and part_low in canon_words:
                        if best_part is None or len(part_low) > len(best_part[2]):
                            best_part = (p_s, p_e, part_raw)
                if best_part is not None:
                    p_start, p_end, p_text = best_part
                    s_char = s_char + p_start
                    e_char = s_char + (p_end - p_start)
                    s_clean = p_text

            if is_ambig:
                review_reasons.append(f"Ambiguous '{s_clean}' ({' vs '.join(competing)})")
            if m_type == "Fuzzy":
                if conf < self.config.review_confidence_threshold:
                    review_reasons.append(f"Low fuzzy confidence '{s_clean}' -> '{chosen.canonical_option}' ({conf:.1f}%)")

            matches.append(
                ExtractedMatch(
                    attribute_name=chosen.attribute_name,
                    attribute_code=chosen.attribute_code,
                    extracted_value=s_clean,
                    canonical_option=chosen.canonical_option,
                    start_char=s_char,
                    end_char=e_char,
                    start_tok=i,
                    end_tok=j,
                    match_type=m_type,
                    confidence=conf,
                    is_ambiguous=is_ambig,
                    competing_attributes=competing,
                    attribute_id=chosen.attribute_id,
                    is_derived_alias=chosen.is_derived_alias,
                )
            )

        # Enforce one normalized value -> one attribute key (multiple distinct values per key are allowed)
        val_best: Dict[str, Tuple[Tuple[int, float, int], str]] = {}
        for m in matches:
            v_norm = normalize_phrase(m.extracted_value, hyphen_to_space=False)
            if not v_norm:
                continue
            rank = (
                0 if m.is_derived_alias else 1,
                round(m.confidence, 4),
                self.config.attribute_priority.get(m.attribute_code, 50),
            )
            prev = val_best.get(v_norm)
            if prev is None or rank > prev[0]:
                val_best[v_norm] = (rank, m.attribute_name)

        deduped_matches: List[ExtractedMatch] = []
        for m in matches:
            v_norm = normalize_phrase(m.extracted_value, hyphen_to_space=False)
            if v_norm and val_best.get(v_norm, (None, m.attribute_name))[1] != m.attribute_name:
                continue
            deduped_matches.append(m)
        matches = deduped_matches

        # Collect unmatched non-stopword words (grouping contiguous unmatched spans)
        unmatched_words: List[str] = []
        idx = 0
        while idx < n_tok:
            if not claimed[idx] and not tokens[idx].is_stopword:
                start_idx = idx
                while idx < n_tok and not claimed[idx] and not tokens[idx].is_stopword:
                    idx += 1
                phrase = " ".join(tokens[k].clean for k in range(start_idx, idx))
                unmatched_words.append(phrase)
            else:
                idx += 1
        for _, sub_u in extra_unmatched_from_slash:
            unmatched_words.append(sub_u)

        if unmatched_words:
            review_reasons.append(f"Unmatched: {', '.join(unmatched_words)}")

        # Build left-to-right format sequence
        format_sequence: List[Tuple[str, str]] = []
        for m in matches:
            if (
                self.config.collapse_consecutive_same_attr
                and format_sequence
                and format_sequence[-1][0] == m.attribute_name
            ):
                prev_attr, prev_val = format_sequence[-1]
                format_sequence[-1] = (prev_attr, f"{prev_val}, {m.extracted_value}")
            else:
                format_sequence.append((m.attribute_name, m.extracted_value))

        format_signature = " > ".join(attr for attr, _ in format_sequence) if format_sequence else "(Unmatched)"

        # Build structured attributes dict for JSON (preserving insertion order, joining multi-occurrences cleanly)
        attr_values_map: Dict[str, List[str]] = {}
        seen_vals_per_attr: Dict[str, Set[str]] = {}
        assigned_norm_vals: Set[str] = set()
        for m in matches:
            v_norm = normalize_phrase(m.extracted_value, hyphen_to_space=False)
            vals = attr_values_map.setdefault(m.attribute_name, [])
            seen_set = seen_vals_per_attr.setdefault(m.attribute_name, set())
            if v_norm not in seen_set:
                seen_set.add(v_norm)
                vals.append(m.extracted_value)
            if v_norm:
                assigned_norm_vals.add(v_norm)

        attributes_dict: Dict[str, str] = {k: ", ".join(v) for k, v in attr_values_map.items()}
        if (
            brand_str
            and "Brand" not in attributes_dict
            and self.config.include_ref_brand_in_json
            and normalize_phrase(brand_str, hyphen_to_space=False) not in assigned_norm_vals
        ):
            # Place Brand cleanly while preserving extracted attributes
            attributes_dict = {"Brand": brand_str, **attributes_dict}

        # Build other_attributes_dict from Not-Mapped spans without reusing any value assigned in attributes_dict
        other_attr_values_map: Dict[str, List[str]] = {}
        seen_other_vals: Dict[str, Set[str]] = {}
        other_assigned_vals: Set[str] = set(assigned_norm_vals)
        for _sc, _ec, _i, _j, u_clean, u_cands, u_mtype, _uconf in unapproved_items:
            if u_mtype == "Reference":
                continue
            u_norm = normalize_phrase(u_clean, hyphen_to_space=False)
            if u_norm and u_norm in other_assigned_vals:
                continue
            u_chosen, _, _ = self._disambiguate(
                candidates=u_cands,
                ref_brand_lower=ref_brand_lower,
                ref_cat_lower=ref_cat_lower,
                in_clause_active=_i > first_in_idx,
                has_later_in_color=False,
                has_adjacent_material=False,
                collection_already_found=(collections_matched > 0) or ("Collection" in other_attr_values_map),
                span_norm=normalize_phrase(u_clean),
                attr_priority_pcts=None,
            )
            vals_u = other_attr_values_map.setdefault(u_chosen.attribute_name, [])
            seen_u = seen_other_vals.setdefault(u_chosen.attribute_name, set())
            if u_norm not in seen_u:
                seen_u.add(u_norm)
                vals_u.append(u_clean)
            if u_norm:
                other_assigned_vals.add(u_norm)
        other_attributes_dict: Dict[str, str] = {k: ", ".join(v) for k, v in other_attr_values_map.items()}

        extracted_brand = attr_values_map.get("Brand", [brand_str])[0] if ("Brand" in attr_values_map or brand_str) else ""
        extracted_collection = ", ".join(attr_values_map.get("Collection", []))
        # Extracted Category prefers matched product type from name, else XLSX category
        extracted_category = ""
        for cat_attr in ("PType", "Bed Type", "Chair Type", "Chair Type (Livingroom)", "Desk Type", "Clock Type", "Type Group"):
            if cat_attr in attr_values_map:
                extracted_category = ", ".join(attr_values_map[cat_attr])
                break
        if not extracted_category:
            extracted_category = cat_str

        # Calculate overall Confidence Score (0-100)
        non_sw_total = sum(1 for t in tokens if not t.is_stopword)
        if non_sw_total == 0 or not matches:
            confidence_score = 0.0
        else:
            matched_tok_weights: List[float] = []
            for m in matches:
                span_tok_count = max(1, m.end_tok - m.start_tok)
                penalty = 10.0 if m.is_ambiguous else 0.0
                matched_tok_weights.extend([max(0.0, m.confidence - penalty)] * span_tok_count)
            explained_count = min(non_sw_total, len(matched_tok_weights))
            avg_match_conf = sum(matched_tok_weights) / max(1, len(matched_tok_weights))
            coverage = explained_count / non_sw_total
            confidence_score = round(avg_match_conf * (0.4 + 0.6 * coverage), 2)

        has_ambiguity = any(m.is_ambiguous for m in matches)
        has_low_fuzzy = any(m.match_type == "Fuzzy" and m.confidence < self.config.review_confidence_threshold for m in matches)

        if not matches:
            extraction_status = "Needs Review"
            review_required = True
        elif has_ambiguity or has_low_fuzzy:
            extraction_status = "Needs Review"
            review_required = True
        elif unmatched_words:
            extraction_status = "Partial"
            review_required = confidence_score < self.config.review_confidence_threshold
        else:
            extraction_status = "Complete"
            review_required = False

        extracted_json = json.dumps(attributes_dict, ensure_ascii=False)

        result = ExtractionResult(
            original_name=raw_name,
            ref_brand=brand_str,
            ref_category=cat_str,
            extracted_brand=extracted_brand,
            extracted_collection=extracted_collection,
            extracted_category=extracted_category,
            matches=matches,
            attributes_dict=attributes_dict,
            extracted_json=extracted_json,
            unmatched_words=unmatched_words,
            extraction_status=extraction_status,
            confidence_score=confidence_score,
            review_required=review_required,
            review_reasons=review_reasons,
            format_signature=format_signature,
            format_sequence=format_sequence,
            other_attributes_dict=other_attributes_dict,
        )
        self._product_cache[cache_key] = result
        return result


def _match_assigned_tokens(
    product_name: Any,
    assigned_values: Iterable[str],
    stopwords: Set[str] = DEFAULT_STOPWORDS,
    claimed_tok_indices: Optional[Set[int]] = None,
) -> Tuple[str, List[Token], Set[str], List[bool], List[Tuple[int, int]]]:
    """Match comma-separated `assigned_values` phrases against tokenized `product_name`."""
    raw_name = "" if product_name is None else str(product_name)
    if raw_name.lower() == "nan":
        raw_name = ""
    unescaped = html.unescape(raw_name)
    if not unescaped.strip():
        return unescaped, [], set(), [], []

    tokens = tokenize_product_name(unescaped, stopwords)
    if not tokens:
        return unescaped, [], set(), [], []

    assigned_phrases: Set[str] = set()
    max_phrase_len = 1
    for val_str in assigned_values:
        for part in str(val_str or "").split(","):
            raw_part = part.strip()
            if not raw_part:
                continue
            for hyph in (False, True):
                pn = normalize_phrase(raw_part, hyphen_to_space=hyph)
                if pn:
                    assigned_phrases.add(pn)
                    max_phrase_len = max(max_phrase_len, len(pn.split()))
            if "." in raw_part:
                dotless = normalize_phrase(re.sub(r"(?<!\d)\.(?!\d)", "", raw_part), hyphen_to_space=True)
                if dotless:
                    assigned_phrases.add(dotless)
                    max_phrase_len = max(max_phrase_len, len(dotless.split()))

    n_tok = len(tokens)
    claimed = [
        (i in claimed_tok_indices and "/" not in tokens[i].clean) if claimed_tok_indices else False
        for i in range(n_tok)
    ]
    matched_spans: List[Tuple[int, int]] = []

    if assigned_phrases:
        max_l = min(n_tok, max_phrase_len)
        for span_len in range(max_l, 0, -1):
            i = 0
            while i <= n_tok - span_len:
                j = i + span_len
                if any(claimed[i:j]):
                    i += 1
                    continue
                if span_len == 1 and tokens[i].is_stopword:
                    i += 1
                    continue
                span_clean = " ".join(t.clean for t in tokens[i:j])
                norm_s = normalize_phrase(span_clean, hyphen_to_space=False)
                hnorm_s = normalize_phrase(span_clean, hyphen_to_space=True)
                if norm_s in assigned_phrases or hnorm_s in assigned_phrases:
                    for k in range(i, j):
                        claimed[k] = True
                    matched_spans.append((tokens[i].start, tokens[j - 1].end))
                    i = j
                else:
                    i += 1

    matched_spans.sort(key=lambda sp: (sp[0], sp[1]))
    return unescaped, tokens, assigned_phrases, claimed, matched_spans


def find_value_spans_in_name(
    product_name: Any,
    target_values: Iterable[str],
    stopwords: Set[str] = DEFAULT_STOPWORDS,
) -> Tuple[List[Tuple[int, int]], str]:
    """Return sorted character spans `(start, end)` in `product_name` matching `target_values`."""
    unescaped, tokens, assigned_phrases, claimed, matched_spans = _match_assigned_tokens(
        product_name, target_values, stopwords=stopwords
    )
    if not tokens or not assigned_phrases:
        return [], unescaped

    # Also match slash-delimited sub-tokens (e.g. White/Gold where Gold is missing)
    for i, tok in enumerate(tokens):
        if claimed[i] or tok.is_stopword or "/" not in tok.clean:
            continue
        sub_toks = _split_slash_tokens([tok], stopwords)
        if len(sub_toks) > 1:
            for sub in sub_toks:
                if sub.is_stopword:
                    continue
                sn = normalize_phrase(sub.clean, hyphen_to_space=False)
                sh = normalize_phrase(sub.clean, hyphen_to_space=True)
                if sn in assigned_phrases or sh in assigned_phrases:
                    matched_spans.append((sub.start, sub.end))

    matched_spans.sort(key=lambda sp: (sp[0], sp[1]))
    return matched_spans, unescaped


def compute_unidentified_words_and_spans(
    product_name: Any,
    assigned_values: Iterable[str],
    stopwords: Set[str] = DEFAULT_STOPWORDS,
    claimed_tok_indices: Optional[Set[int]] = None,
) -> Tuple[List[str], List[Tuple[int, int]], str]:
    """
    Identify non-stopword words in `product_name` that are not assigned to any attribute
    (neither approved `Data` nor unapproved `other_attributes`).

    Returns:
      - unique unidentified words (comma-safe order preserving first occurrence per word)
      - character offset spans `(start, end)` on `html.unescape(product_name)` for highlighting
      - unescaped `product_name` string
    """
    unescaped, tokens, assigned_phrases, claimed, _ = _match_assigned_tokens(
        product_name,
        assigned_values,
        stopwords=stopwords,
        claimed_tok_indices=claimed_tok_indices,
    )
    if not tokens:
        return [], [], unescaped

    words: List[str] = []
    seen_words_low: Set[str] = set()
    spans: List[Tuple[int, int]] = []

    for i, tok in enumerate(tokens):
        if claimed[i] or tok.is_stopword:
            continue
        if "/" in tok.clean and len(tok.clean) > 1:
            sub_toks = _split_slash_tokens([tok], stopwords)
            if len(sub_toks) > 1:
                for sub in sub_toks:
                    if sub.is_stopword:
                        continue
                    sn = normalize_phrase(sub.clean, hyphen_to_space=False)
                    sh = normalize_phrase(sub.clean, hyphen_to_space=True)
                    if sn in assigned_phrases or sh in assigned_phrases:
                        continue
                    spans.append((sub.start, sub.end))
                    w_low = sub.clean.lower()
                    if w_low not in seen_words_low:
                        seen_words_low.add(w_low)
                        words.append(sub.clean)
                continue
        spans.append((tok.start, tok.end))
        w_low = tok.clean.lower()
        if w_low not in seen_words_low:
            seen_words_low.add(w_low)
            words.append(tok.clean)

    return words, spans, unescaped
