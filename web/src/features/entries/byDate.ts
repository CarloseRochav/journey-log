interface DateGroup<T> {
  date: string;
  items: T[];
}

/** Groups what is already ordered by date, keeping its order. */
export function byDate<T>(
  items: T[],
  dateOf: (item: T) => string,
): DateGroup<T>[] {
  const groups: DateGroup<T>[] = [];
  for (const item of items) {
    const date = dateOf(item);
    const last = groups.at(-1);
    if (last?.date === date) last.items.push(item);
    else groups.push({ date, items: [item] });
  }
  return groups;
}
