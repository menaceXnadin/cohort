import React from 'react';
import { QRCodeSVG } from 'qrcode.react';
import { day } from '@/components/hr/format';
import { api, type IdCard as Card, type University } from '@/integrations/api/client';

export type CardKind = 'student' | 'staff';

interface Props {
  card: Card;
  kind: CardKind;
  university: University;
  issuedOn: string;
  validUntil: string;
}

// A bank card's size (ISO ID-1). `paper` keeps the light colours in dark mode.
const FACE =
  'paper relative flex h-[54mm] w-[85.6mm] shrink-0 flex-col overflow-hidden rounded-[3mm] border border-border-default bg-surface-default text-text-primary [print-color-adjust:exact]';

const Line: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div>
    <dt className="text-[5.5pt] leading-tight text-text-muted">{label}</dt>
    <dd className="text-[7.5pt] font-semibold leading-tight tabular-nums">{children}</dd>
  </div>
);

export const CardFront: React.FC<Props> = ({ card, kind, university, validUntil }) => (
  <section aria-label={`ID card of ${card.name}, front`} className={FACE}>
    <header className="flex h-[12mm] shrink-0 items-center gap-[2mm] bg-brand px-[3mm] text-text-inverse">
      {university.logo_at && (
        <img
          src={api.university.logoUrl(university.logo_at)} alt=""
          className="h-[9mm] max-w-[20mm] shrink-0 rounded-[1mm] bg-surface-default object-contain p-[0.8mm]"
        />
      )}
      <p className="line-clamp-2 min-w-0 flex-1 break-words text-[9pt] font-semibold leading-tight">{university.name}</p>
      <p className="shrink-0 text-[7pt] font-semibold">{kind === 'student' ? 'Student' : 'Staff'}</p>
    </header>
    <div className="flex min-h-0 flex-1 gap-[3mm] p-[3mm]">
      <img src={card.photo} alt={`Photo of ${card.name}`} className="h-[30mm] w-[25mm] shrink-0 rounded-[1mm] object-cover" />
      <div className="flex min-w-0 flex-1 flex-col justify-between">
        <div>
          <p className="line-clamp-2 break-words text-[10.5pt] font-semibold leading-tight">{card.name}</p>
          <p className="mt-[0.7mm] line-clamp-2 break-words text-[7.5pt] leading-tight text-text-secondary">{card.title}</p>
          {card.detail && <p className="line-clamp-1 break-words text-[7pt] leading-tight text-text-muted">{card.detail}</p>}
        </div>
        <div className="flex items-end justify-between gap-[2mm]">
          <dl className="min-w-0 space-y-[1mm]">
            <Line label={kind === 'student' ? 'Student ID' : 'Staff number'}><span className="break-all">{card.number}</span></Line>
            <Line label="Valid until">{day(validUntil)}</Line>
          </dl>
          <QRCodeSVG value={card.number} level="M" marginSize={0} bgColor="#FFFFFF" fgColor="#000000" className="h-[14mm] w-[14mm] shrink-0" aria-hidden />
        </div>
      </div>
    </div>
  </section>
);

export const CardBack: React.FC<Props> = ({ card, university, issuedOn }) => {
  const contact = [university.phone, university.email, university.website].filter(Boolean);
  return (
    <section aria-label={`ID card of ${card.name}, back`} className={FACE}>
      <div className="flex min-h-0 flex-1 flex-col justify-between p-[4mm]">
        <div className="space-y-[1mm] text-[7.5pt] leading-snug">
          <p>This card belongs to the university and is for {card.name} only.</p>
          {(university.name || university.address || contact.length > 0) && (
            <div>
              <p className="text-text-muted">If you find it, please return it to:</p>
              {university.name && <p className="line-clamp-2 font-semibold">{university.name}</p>}
              {university.address && <p className="line-clamp-2">{university.address}</p>}
              {contact.length > 0 && <p className="line-clamp-2 break-words">{contact.join(' · ')}</p>}
            </div>
          )}
        </div>
        <div className="flex items-end justify-between gap-[4mm]">
          <dl><Line label="Issued on">{day(issuedOn)}</Line></dl>
          <p className="w-[35mm] border-t border-border-strong pt-[0.7mm] text-center text-[6.5pt] text-text-muted">{university.card_signer || 'Signature'}</p>
        </div>
      </div>
      <div className="h-[3mm] shrink-0 bg-brand" />
    </section>
  );
};
