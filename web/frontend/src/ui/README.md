# Workspace UI primitives

Use these components for recurring workspace patterns so spacing and behavior stay consistent:

- `UiButton` renders a native button. Set `variant` to `primary`, `secondary` (default), or `icon`; pass native attributes such as `type`, `disabled`, `form`, and accessible labels as usual.
- `UiBadge` provides the shared compact chip; pass contextual color classes when needed.
- `WorkspaceCard` provides the workspace article surface with named `header` and `actions` slots and a default body slot. Existing legacy callers without named slots retain their original markup. Add `clickable-card` and keyboard support when the card opens details.
- `CardHeading` lays out a title and a right-aligned status chip.
- `ExampleField` frames example input and output content; `ColoredTextarea` provides the editable, syntax-colored text.
- `EmptyState` provides the common empty surface.
- `MenuItem` and `MenuInfo` provide consistent submenu items and metadata. `PopoverMenu` handles positioning, dismissal, and the trigger.
- `StandardDialog` provides the dialog shell and its named, pinned `actions` slot. `SidebarDropdown` provides the shared sidebar section.
- `UiAccordion` provides the shared disclosure box and emits its native toggle event; `HelpPopover` provides a positioned, dismissible explanation. Use `SettingField` for aligned labels, controls and help in settings forms.
- `PaginationControls` provides the shared previous/next controls for paged workspace lists.
- `StepProgress` provides the setup progress bar and optional step labels. Project icon names and their Heroicons components are mapped in `../project-icons.js`; keep that list consistent with the server allowlist.

Keep data fetching, validation, navigation, and action handlers in the feature components. These primitives intentionally retain native element semantics and accept normal attributes and events.

- `WorkspacePageHeader` provides a compact, reusable title and named `toolbar` slot in a 77px header; the optional helpText prop shows contextual hover guidance.
- `UiContextMenu` and `UiContextMenuItem` provide consistent, headed context menus and items; callers own positioning and dismissal.
- `ValidatorInspector` uses the shared accordion; the graph viewport preserves its center during the sidebar transition and respects reduced-motion preferences.
