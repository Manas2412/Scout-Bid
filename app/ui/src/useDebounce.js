import { useEffect, useState } from "react";

// Returns a debounced copy of `value` that updates only after `delay` ms of
// no changes — used to avoid firing a search request on every keystroke.
export default function useDebounce(value, delay = 300) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(id);
  }, [value, delay]);
  return debounced;
}
