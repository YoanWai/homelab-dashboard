export const VIEWS = [
  { id: "overview", label: "Overview", path: "/" },
  { id: "health", label: "Health", path: "/health" },
  { id: "services", label: "Services", path: "/services" },
  { id: "containers", label: "Containers", path: "/containers" },
  { id: "ci", label: "CI", path: "/ci" },
  { id: "history", label: "History", path: "/history" },
] as const;

export type ViewId = (typeof VIEWS)[number]["id"];

export const pathOf = (id: ViewId) => VIEWS.find((view) => view.id === id)!.path;

export const viewFromPath = (path: string): ViewId | null => VIEWS.find((view) => view.path === path)?.id ?? null;
