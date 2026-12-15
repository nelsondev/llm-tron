# Workspace UI primitives

Use these components for recurring workspace patterns so spacing and behavior stay consistent:

- `UiButton` renders a native button. Set `variant` to `primary`, `secondary` (default), or `icon`; pass native attributes such as `type`, `disabled`, `form`, and accessible labels as usual.
- `UiBadge` provides the shared compact chip; pass contextual color classes when needed.
- `WorkspaceCard` provides the workspace article surface; use `workspace-card__body` and `workspace-card__actions` for its content and footer. Add `clickable-card` and keyboard support when the card opens details.
- `CardHeading` lays out a title and a right-aligned status chip.
- `ExampleField` frames example input and output content; `ColoredTextarea` provides the editable, syntax-colored text.
- `EmptyState` provides the common empty surface.
- `MenuItem` and `MenuInfo` provide consistent submenu items and metadata. `PopoverMenu` handles positioning, dismissal, and the trigger.
- `StandardDialog` provides the dialog shell and its named `actions` slot. `SidebarDropdown` provides the shared sidebar section.

Keep data fetching, validation, navigation, and action handlers in the feature components. These primitives intentionally retain native element semantics and accept normal attributes and events.
