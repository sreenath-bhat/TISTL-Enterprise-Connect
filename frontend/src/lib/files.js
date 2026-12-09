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
