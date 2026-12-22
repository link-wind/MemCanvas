import { Children, useEffect, useState, type ReactNode } from "react";
import { Dialog } from "../../components/ui";
import { useCanvasStore } from "../../stores/useCanvasStore";
import { useWorkspaceStore } from "../../stores/useWorkspaceStore";
import { scope } from "../../runtime/runRegistry";
import { reportError } from "../agents/dispatch";

export const imagePath = /\.(?:png|jpe?g|gif|webp)$/i;

export function RepoImage({ path, attachment }: { path: string; attachment?: string }) {
  const client = useWorkspaceStore(s => s.client);
  const cid = useCanvasStore(s => s.activeCanvasId);
  const [url, setURL] = useState("");
  useEffect(() => {
    if (!client || !cid) return;
    let current = true;
    let blob = "";
    const request = attachment ? client.fetchComposerAttachmentBlobUrl(cid, attachment) : client.getRepoImage(path, cid);
    void request.then(value => {
      if (!current) return URL.revokeObjectURL(value);
      blob = value;
      setURL(value);
    }).catch(() => {});
    return () => {
      current = false;
      if (blob) URL.revokeObjectURL(blob);
    };
  }, [client, cid, path, attachment]);
  return url ? <img className="my-2 max-h-52 max-w-full rounded-lg object-contain" src={url} alt={path} /> : null;
}

export function RepoLink({ value }: { value: string }) {
  const [file, show] = useState<string>();
  const path = value.replace(/:\d+(?::\d+)?$/, "").replace(/^\.\//, "");
  const canvas = useCanvasStore(s => s.activeCanvasId);
  async function preview() {
    const { client, current } = scope();
    if (!client) return;
    const data = await client.getRepoFile(path, canvas ?? undefined);
    if (current() && useCanvasStore.getState().activeCanvasId === canvas) show(data.content);
  }
  if (path.startsWith("/") || path.split("/").includes("..") || imagePath.test(path)) return value;
  return <>
    <button type="button" className="mc-repo-link" onClick={() => void preview().catch(reportError)}>{value}</button>
    {file !== undefined && <Dialog open title={value} size="lg" onClose={() => show(undefined)}>
      <pre className="max-h-[65vh] overflow-auto text-xs">{file}</pre>
    </Dialog>}
  </>;
}

const reference = /(?<![\w./:@-])((?:\.\/)?(?:[\w@.-]+\/)*[\w.-]+\.(?:[cm]?[jt]sx?|pyi?|rs|css|json|html?|mdx?|toml|ya?ml|go|java|kt|swift|rb|sql|sh|cpp|c|h|vue|svelte|txt|xml|tsx?)(?::\d+(?::\d+)?)?)(?![\w/-])/gi;

export function repoLinks(children: ReactNode) {
  return Children.map(children, child => typeof child === "string" ?
    child.split(reference).map((value, i) => i % 2 ? <RepoLink key={i} value={value} /> : value) : child);
}
