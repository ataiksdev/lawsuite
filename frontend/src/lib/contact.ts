// Where customers reach Lawmate. Shown on the landing page, billing page and help menu.
import { LEGAL_ENTITY } from './legal-content';

export const SUPPORT_EMAIL = LEGAL_ENTITY.supportEmail;

// International format without "+" or spaces, e.g. 2348012345678. Empty hides WhatsApp links.
export const SUPPORT_WHATSAPP = (process.env.NEXT_PUBLIC_SUPPORT_WHATSAPP ?? '').replace(/[^0-9]/g, '');

export function whatsappLink(message = 'Hello Lawmate, I have a question.'): string | null {
  if (!SUPPORT_WHATSAPP) return null;
  return `https://wa.me/${SUPPORT_WHATSAPP}?text=${encodeURIComponent(message)}`;
}

/** The company line for footers, with the RC number once it has been filled in. */
export function companyLine(): string {
  const rc = LEGAL_ENTITY.rcNumber.startsWith('[') ? '' : `, RC ${LEGAL_ENTITY.rcNumber}`;
  return `Lawmate is a product of ${LEGAL_ENTITY.name}${rc}, Abuja, Nigeria.`;
}
