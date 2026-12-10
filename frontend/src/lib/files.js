import { useEffect, useState } from "react";
import { toast } from "sonner";
import { errMsg } from "@/lib/api";

export async function uploadFile(api, file) {
  const fd = new FormData();
  fd.append("file", file);
  const r = await api.post("/files", fd, { headers: { "Content-Type": "multipart/form-data" } });
  return r.data;
}

export async function openFile(api, fileId) {
  try {
    const r = await api.get(`/files/${fileId}`, { responseType: "blob" });
    const url = URL.createObjectURL(r.data);
    window.open(url, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  } catch (e) {
    toast.error(errMsg(e));
  }
}

export function useFileUrl(api, fileId) {
  const [url, setUrl] = useState(null);
  useEffect(() => {
    if (!fileId) { setUrl(null); return undefined; }
    let live = true, made = null;
    api.get(`/files/${fileId}`, { responseType: "blob" }).then((r) => { if (live) { made = URL.createObjectURL(r.data); setUrl(made); } }).catch(() => live && setUrl(null));
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [api, fileId]);
  return url;
}
