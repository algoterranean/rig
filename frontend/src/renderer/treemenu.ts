// The file tree's context menu (WORKSPACE.md sections 5.4 and 8.2): which
// items it has for the row it was opened on.  Apart from the tree itself,
// which is a part of the page, so that what is offered can be tested.

export interface MenuItem {
  id: string;
  label: string;
}

/**
 * The items for `row`, or for the empty space under the rows when it is null.
 * `compare` is the full path of the file that was selected for comparing, and
 * `path` is the full path of `row`.
 */
export function treeMenuItems(row: { kind: string } | null, path: string, compare: string | null): MenuItem[] {
  const items: MenuItem[] = [
    { id: "new_file", label: "New File…" },
    { id: "new_folder", label: "New Folder…" },
  ];
  if (row) {
    items.push({ id: "rename", label: "Rename…" }, { id: "delete", label: "Delete" }, { id: "copy", label: "Copy Path" });
    if (row.kind !== "directory") {
      // Two files are compared: one is chosen first, and then the other.
      items.push({ id: "compare_select", label: "Select for Compare" });
      if (compare !== null && compare !== path) items.push({ id: "compare_with", label: "Compare with Selected" });
    }
  } else {
    items.push({ id: "refresh", label: "Read the Files Again" });
  }
  items.push({ id: "reveal", label: "Reveal in File Manager" });
  return items;
}
