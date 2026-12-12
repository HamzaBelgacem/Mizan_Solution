import { createContext, useContext } from "react";
import type { AppConfig } from "./api";

export interface AppCtx {
  config: AppConfig | undefined;
  suite: string;
  setSuite: (s: string) => void;
  openRun: () => void;
  /** Bumped after runs are created or changed so pages refetch. */
  refreshKey: number;
  bump: () => void;
}

export const AppContext = createContext<AppCtx>({
  config: undefined,
  suite: "",
  setSuite: () => undefined,
  openRun: () => undefined,
  refreshKey: 0,
  bump: () => undefined,
});

export const useApp = () => useContext(AppContext);
