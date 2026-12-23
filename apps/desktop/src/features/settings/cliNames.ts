import type { CodingAgentId } from "../../api/types";

export const cliNames: Record<CodingAgentId, string> = {
  codex: "Codex",
  claude: "Claude Code",
  gemini: "Gemini CLI",
  agy: "Antigravity (agy)",
  dsh: "DSH",
  custom: "Custom",
};
export const cliIds = Object.keys(cliNames) as CodingAgentId[];
