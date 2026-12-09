import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import axios from "axios";
import { useAuth } from "@clerk/react";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const Ctx = createContext(null);

export function errMsg(e) {
  const d = e?.response?.data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => x.msg).join(", ");
  return e?.message || "Something went wrong";
}

export function ApiProvider({ children }) {
  const { getToken } = useAuth();
  const client = useMemo(() => {
    const c = axios.create({ baseURL: API });
    c.interceptors.request.use(async (cfg) => {
      const t = await getToken();
      if (t) cfg.headers.Authorization = `Bearer ${t}`;
      return cfg;
    });
    return c;
  }, [getToken]);
  const [me, setMe] = useState(null);
  const [meError, setMeError] = useState(null);
  const [approvals, setApprovals] = useState(0);

  const refreshMe = useCallback(async () => {
    try {
      const r = await client.get("/me");
      setMe(r.data);
      setMeError(null);
    } catch (e) {
      setMeError(errMsg(e));
    }
  }, [client]);

  const refreshApprovals = useCallback(async () => {
    try {
      const r = await client.get("/approvals");
      setApprovals(r.data.length);
    } catch {}
  }, [client]);

  useEffect(() => { refreshMe(); refreshApprovals(); }, [refreshMe, refreshApprovals]);

  const value = { api: client, me, meError, refreshMe, approvals, refreshApprovals };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useApi = () => useContext(Ctx);

export function useFetch(path, deps = []) {
  const { api } = useApi();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    try {
      const r = await api.get(path);
      setData(r.data);
      setError(null);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, path, ...deps]);
  useEffect(() => { load(); }, [load]);
  return { data, error, loading, reload: load, setData };
}
