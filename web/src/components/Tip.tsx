/** A small ⓘ that explains a control on hover or keyboard focus. */
export default function Tip({ text }: { text: string }) {
  return (
    <span className="tip" tabIndex={0} aria-label={text} role="note">
      ⓘ<span className="tip-body" role="tooltip">{text}</span>
    </span>
  );
}
