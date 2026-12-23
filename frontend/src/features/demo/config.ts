import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

/** Set by the server and fixed while it runs. */
export function useDemoMode() {
  const { data, isPending } = useQuery({
    queryKey: ["config"],
    queryFn: () => api<{ demo_mode: boolean }>("/config"),
    staleTime: Infinity,
  });
  return { isDemo: data?.demo_mode ?? false, isPending };
}
