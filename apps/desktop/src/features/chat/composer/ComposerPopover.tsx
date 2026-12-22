import { Popover, type PopoverProps } from "../../../components/ui";
import type { Picker } from "./usePickerFocusReturn";

// The editor and all its triggers share an outer anchor. Never shift along
// the vertical axis: shrink the scrolling surface to --available-height.
export function ComposerPopover({ picker, className, ...props }: PopoverProps & { picker: Picker }) {
  return (
    <Popover
      open
      anchor={picker.card}
      positionerClassName="mc-above-editor"
      side="top"
      collisionPadding={8}
      initialFocus={false}
      finalFocus={false}
      role="presentation"
      onOpenChange={(open, details) => {
        if (open) return;
        const target = details.event.target;
        // A second press on the same trigger must toggle exactly once. The
        // trigger's click runs after Base UI's outside pointerdown.
        if (
          details.reason === "outside-press" &&
          target instanceof Element &&
          target.closest('[aria-expanded="true"]') &&
          picker.card.current?.parentElement?.contains(target)
        ) {
          details.cancel();
          return;
        }
        picker.close();
      }}
      className={"mc-float " + className}
      {...props}
    />
  );
}
