"""Chapter: Making new parts with HypnoMix (the Create tools). The complete course teaches all ten lessons; the published tour is unchanged."""
from hypnomix.app.lessons._common import place
from hypnomix.app.lessons import ch14_create_steps

_STEPS = ch14_create_steps.STEPS
CHAPTER = dict(id="create", levels=("az",), title="Making new parts with HypnoMix",
               sub="a lead sheet, a drum, a bass, a pad, a hook, a texture and a space: made by rule from your own song, heard before you keep them",
               steps=place(_STEPS, [s["id"] for s in _STEPS]))
