import React, { useEffect, useState } from 'react';
import { Tooltip } from '@fluentui/react-components';

interface Hint {
  target: HTMLElement;
  text: string;
}

const DELAY = 300;

/**
 * Shows every `title="…"` as a Fluent tooltip instead of the browser's own one, on hover and on
 * keyboard focus. The attribute is taken away only while the pointer is over the element.
 */
const TitleTooltips: React.FC = () => {
  const [hint, setHint] = useState<Hint | null>(null);

  useEffect(() => {
    let hovered: Hint | null = null;
    let timer = 0;

    const clear = () => {
      window.clearTimeout(timer);
      if (hovered && !hovered.target.hasAttribute('title')) hovered.target.setAttribute('title', hovered.text);
      hovered = null;
      setHint(null);
    };
    const find = (event: Event) =>
      event.target instanceof Element ? event.target.closest<HTMLElement>('[title]:not(iframe)') : null;

    const onOver = (event: PointerEvent) => {
      const inside = hovered && event.target instanceof Node && hovered.target.contains(event.target);
      const target = find(event);
      if (inside && (!target || !hovered!.target.contains(target))) return;
      clear();
      const text = target?.getAttribute('title');
      if (!target || !text) return;
      const next = { target, text };
      hovered = next;
      target.removeAttribute('title');
      timer = window.setTimeout(() => setHint(next), DELAY);
    };
    const onFocus = (event: FocusEvent) => {
      const target = find(event);
      const text = target?.getAttribute('title');
      if (target && text && target === event.target && target.matches(':focus-visible')) setHint({ target, text });
    };
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && setHint(null);

    document.addEventListener('pointerover', onOver);
    document.documentElement.addEventListener('pointerleave', clear);
    document.addEventListener('pointerdown', clear, true);
    document.addEventListener('focusin', onFocus, true);
    document.addEventListener('focusout', clear, true);
    document.addEventListener('scroll', clear, true);
    document.addEventListener('keydown', onKey, true);
    return () => {
      clear();
      document.removeEventListener('pointerover', onOver);
      document.documentElement.removeEventListener('pointerleave', clear);
      document.removeEventListener('pointerdown', clear, true);
      document.removeEventListener('focusin', onFocus, true);
      document.removeEventListener('focusout', clear, true);
      document.removeEventListener('scroll', clear, true);
      document.removeEventListener('keydown', onKey, true);
    };
  }, []);

  return (
    <Tooltip
      relationship="inaccessible"
      withArrow
      visible={hint !== null}
      positioning={{ target: hint?.target }}
      content={{ children: hint?.text, style: { whiteSpace: 'pre-line' } }}
    />
  );
};

export default TitleTooltips;
