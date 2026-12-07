from memcanvas.runtime.async_runtime import (
    INTERACTIVE_SYSTEM_PROMPT,
    AgentEvent,
    ApprovalHandler,
    AsyncAgentRuntime,
    HITLDecision,
    QuestionHandler,
    UserQuestionResponse,
)
from memcanvas.runtime.cost import CostSummary, CostTracker
from memcanvas.runtime.gateway import (
    DiscoveredModel,
    ModelPricing,
    ModelProfile,
    ProviderAdapter,
    ProviderConfig,
    ProviderGateway,
)
from memcanvas.runtime.llm import (
    AnthropicProvider,
    ChatMessage,
    GeminiProvider,
    ImageAttachmentInput,
    LLMProvider,
    LLMResponse,
    OpenAICompatibleProvider,
    StreamChunk,
    ToolCall,
)
from memcanvas.runtime.protocol import MemoryBackend, TaskState, ToolResult, ToolSpec
from memcanvas.runtime.run_types import AgentRunResult, StepTrace
from memcanvas.runtime.skills import SkillTemplate, get_skill, list_skills
from memcanvas.runtime.toolsets import (
    ComposableBackend,
    RegisteredTool,
    build_epistemic_canvas_tools,
    run_epistemic_lint,
)

__all__ = [
    "INTERACTIVE_SYSTEM_PROMPT",
    "AgentEvent",
    "AgentRunResult",
    "AgentRuntime",
    "AnthropicProvider",
    "ApprovalHandler",
    "AsyncAgentRuntime",
    "ChatMessage",
    "ComposableBackend",
    "CostSummary",
    "CostTracker",
    "DiscoveredModel",
    "GeminiProvider",
    "HITLDecision",
    "ImageAttachmentInput",
    "LLMProvider",
    "LLMResponse",
    "MemoryBackend",
    "ModelPricing",
    "ModelProfile",
    "OpenAICompatibleProvider",
    "ProviderAdapter",
    "ProviderConfig",
    "ProviderGateway",
    "QuestionHandler",
    "RegisteredTool",
    "SkillTemplate",
    "StepTrace",
    "StreamChunk",
    "TaskState",
    "ToolCall",
    "UserQuestionResponse",
    "ToolResult",
    "ToolSpec",
    "build_epistemic_canvas_tools",
    "get_skill",
    "list_skills",
    "run_epistemic_lint",
]


def __getattr__(name: str) -> type:
    if name == "AgentRuntime":
        from memcanvas.runtime.agent_runtime import AgentRuntime

        globals()[name] = AgentRuntime
        return AgentRuntime
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
