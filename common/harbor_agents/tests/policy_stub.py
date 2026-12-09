"""A stand-in scripted policy: harbor_llm's SCRIPTED provider calls factory() for the policy object."""


class _Policy:
    async def create(self, **kwargs):  # pragma: no cover - never called in these tests
        raise NotImplementedError

    async def structured(self, **kwargs):  # pragma: no cover
        raise NotImplementedError


def factory(env=None):
    return _Policy()
