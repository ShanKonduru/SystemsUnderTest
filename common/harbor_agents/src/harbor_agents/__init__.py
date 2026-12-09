"""harbor_agents: the registry and factory behind this repository's agents.

from harbor_agents import registry
registry.names()                                  # ["chat", "claims", ...] (installed agents only)
agent = registry.create("claims", scripted=True)  # settings + LLM + agent, offline
card = registry.get("claims").card(base_url="http://127.0.0.1:8100")

Each app declares an AgentSpec and registers it under the entry-point group "harbor.agents". The SOP the specs
declare against is docs/agent-sop.md.
"""

from harbor_agents.episodes import (
    EpisodeStore,
    MemoryEpisodeStore,
    RedisEpisodeStore,
    SqliteEpisodeStore,
    episode_store,
)
from harbor_agents.lock import SingleWriterError, single_writer
from harbor_agents.registry import ENTRY_POINT_GROUP, AgentRegistry, UnknownAgentError, registry
from harbor_agents.secrets import read_or_create_secret
from harbor_agents.spec import SOP_EXTENSION_URI, AgentSpec, Controls, Interface, Scaling, Skill

__version__ = "0.1.0"

__all__ = [
    "ENTRY_POINT_GROUP",
    "SOP_EXTENSION_URI",
    "AgentRegistry",
    "AgentSpec",
    "Controls",
    "EpisodeStore",
    "Interface",
    "MemoryEpisodeStore",
    "RedisEpisodeStore",
    "Scaling",
    "SingleWriterError",
    "Skill",
    "SqliteEpisodeStore",
    "UnknownAgentError",
    "episode_store",
    "read_or_create_secret",
    "registry",
    "single_writer",
]
