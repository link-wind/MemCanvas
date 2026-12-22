import { useEffect, useState } from "react";
import { FolderOpen, Plus } from "lucide-react";
import { SelectMenu } from "../../components/ui";
import type { Project } from "../../api/types";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { enterProject } from "../../stores/projectNavigation";
import { reportError } from "../agents/dispatch";
import { Icon } from "./DeskControls";

export function ProjectPicker({ zh, add }: { zh: boolean; add: () => void }) {
  const client = useWorkspaceStore(s => s.client);
  const workspace = useWorkspaceStore(s => s.workspace);
  const [projects, setProjects] = useState<Project[]>([]);
  useEffect(() => {
    if (!workspace?.project_id || !client) return;
    let active = true;
    client.listProjects().then(rows => { if (active) setProjects(rows); }).catch(reportError);
    return () => { active = false; };
  }, [client, workspace?.project_id]);
  if (!workspace) return null;
  if (!workspace.project_id) {
    return (
      <div className="px-1 pb-0.5">
        <button className="desk-row" onClick={add} title={workspace.workspace_dir}>
          <FolderOpen />
          <span>{workspace.name}</span>
        </button>
      </div>
    );
  }
  return <div className="flex min-w-0 items-center gap-1 px-1 pb-0.5">
    <SelectMenu value={workspace.project_id} ariaLabel={zh ? "切换项目" : "Switch project"}
      variant="ghost" className="min-w-0 flex-1" leadingIcon={<FolderOpen size={15} />}
      placeholder={workspace.name}
      options={projects.map(p => ({ value: p.id, label: p.name, description: p.root_path ?? p.kind }))}
      onSelect={id => { if (id !== workspace.project_id) void enterProject({ id }).catch(reportError); }} />
    <Icon label={zh ? "添加项目" : "Add project"} onClick={add}><Plus /></Icon>
  </div>;
}
