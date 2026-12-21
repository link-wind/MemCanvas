import { useSwitchGuard } from "../runtime/switchGuard";
import { useWorkspaceStore } from "../stores/useWorkspaceStore";
import { Button, Dialog } from "./ui";

export function SwitchGuard() {
  const request = useSwitchGuard((s) => s.pending);
  const zh = useWorkspaceStore((s) => s.locale === "zh");
  if (!request) return null;
  const { entries, drafts, finish } = request;
  return (
    <Dialog
      open
      title={zh ? "切换项目？" : "Switch projects?"}
      size="sm"
      onClose={() => finish(false)}
      footer={
        <>
          <Button autoFocus onClick={() => finish(false)}>
            {zh ? "留在当前项目" : "Stay in project"}
          </Button>
          <Button onClick={() => finish(true)}>
            {entries.length
              ? zh
                ? "停止并切换"
                : "Stop and switch"
              : zh
                ? "丢弃草稿并切换"
                : "Discard drafts and switch"}
          </Button>
        </>
      }
    >
      <div className="space-y-3 p-5 text-sm">
        {!!entries.length && <p>{zh ? "以下运行和计划会停止。" : "These runs and plans will stop."}</p>}
        {entries.map(([id, title]) => (
          <p key={id} className="break-words">
            {title} · {id}
          </p>
        ))}
        {!!drafts && (
          <p>{zh ? `将丢弃 ${drafts} 份未发送的草稿。` : `${drafts} unsent drafts will be discarded.`}</p>
        )}
      </div>
    </Dialog>
  );
}
