from db.models import Platform
from affiliate.llm.adapter import LLMProvider, LLMResponse, get_provider, parse_json_object
from affiliate.planner.prompt import SYSTEM_PROMPT, build_user_prompt
from affiliate.planner.schema import EditPlan, InvalidPlan, validate_plan
from affiliate.specs import load_brand, load_platforms


def generate_edit_plan(
    *,
    transcript: str,
    duration_s: float,
    product_name: str,
    platforms: list[Platform],
    reviewer_note: str | None = None,
    moods: list[str] | None = None,
    has_narration: bool = True,
    visual: dict | None = None,
    product_details: list[str] | None = None,
    pre_edited: bool = False,
    winning_hooks: list[str] | None = None,
    provider: LLMProvider | None = None,
) -> tuple[EditPlan, list[LLMResponse]]:
    specs, brand = load_platforms(), load_brand()
    user = build_user_prompt(
        transcript=transcript, duration_s=duration_s, product_name=product_name,
        platforms=platforms, specs=specs, brand=brand, reviewer_note=reviewer_note,
        moods=moods, has_narration=has_narration, visual=visual,
        product_details=product_details, pre_edited=pre_edited, winning_hooks=winning_hooks,
    )
    provider = provider if provider is not None else get_provider()
    responses = []
    for attempt in range(2):
        response = provider.complete(SYSTEM_PROMPT, user)
        responses.append(response)
        try:
            plan = validate_plan(
                parse_json_object(response.text), duration_s=duration_s,
                platforms=platforms, specs=specs, brand=brand, moods=moods,
            )
            return plan, responses
        except (ValueError, InvalidPlan) as exc:
            if attempt:
                raise InvalidPlan(str(exc)) from exc
            user += f"\n\nPrevious output:\n{response.text}\n\nError: {exc}\nReturn corrected JSON."
    raise AssertionError("unreachable")
