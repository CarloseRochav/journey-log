import { createContext, useContext } from "react";

import type { LapseOut } from "../../client/types.gen";

export interface LoggedLapse {
  lapse: LapseOut;
  trackerName: string;
}

type ShowUndo = (logged: LoggedLapse) => void;

export const UndoContext = createContext<ShowUndo | undefined>(undefined);

export function useShowUndo(): ShowUndo {
  const showUndo = useContext(UndoContext);
  if (!showUndo) throw new Error("There is no UndoToasts above");
  return showUndo;
}
