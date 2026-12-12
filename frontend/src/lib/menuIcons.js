import {
  Heartbeat, Recycle, Wheelchair, ShoppingCartSimple, HandHeart, Gift, House, CalendarCheck, Storefront,
  Pill, FirstAid, Stethoscope, Baby, PawPrint, Truck, Wallet, ChatCircleDots, Star, Sparkle, SquaresFour,
} from "@phosphor-icons/react";

/** Icons the Customer App CMS can pick for menus (names match the backend list). */
export const MENU_ICONS = {
  heartbeat: Heartbeat, recycle: Recycle, wheelchair: Wheelchair, cart: ShoppingCartSimple, "hand-heart": HandHeart,
  gift: Gift, house: House, calendar: CalendarCheck, storefront: Storefront, pill: Pill, "first-aid": FirstAid,
  stethoscope: Stethoscope, baby: Baby, paw: PawPrint, truck: Truck, wallet: Wallet, chat: ChatCircleDots,
  star: Star, sparkle: Sparkle, grid: SquaresFour,
};
export const menuIcon = (name) => MENU_ICONS[name] || SquaresFour;
export const soonPath = (key) => `/me/coming-soon/${key}`;
