import { useToday } from "../../lib/today";
import { QuickLog } from "./QuickLog";
import { TrackerCards } from "./TrackerCards";

export function TodayPage() {
  const today = useToday();
  return (
    <>
      <QuickLog today={today} />
      <TrackerCards today={today} />
    </>
  );
}
