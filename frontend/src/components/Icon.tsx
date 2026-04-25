/**
 * Icon system — wraps lucide-react with a safe string registry and
 * a category-to-icon mapping so backend strings resolve to consistent icons.
 *
 * Usage:
 *   <Icon name="Plane" className="h-5 w-5" />
 *   <CategoryIcon category="food" className="h-4 w-4" />
 */

import {
  ArrowLeftRight,
  BarChart3,
  Bed,
  Bot,
  Bus,
  Calendar,
  Camera,
  CheckCircle2,
  Circle,
  CircleAlert,
  ClipboardList,
  Compass,
  CreditCard,
  FileText,
  Fuel,
  Home,
  Image,
  Info,
  LayoutDashboard,
  ListChecks,
  Luggage,
  Map,
  MapPin,
  MessageCircle,
  MinusCircle,
  Paperclip,
  PiggyBank,
  Plane,
  Plus,
  RefreshCw,
  ScanLine,
  Settings,
  ShieldAlert,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Store,
  Ticket,
  Train,
  TrendingUp,
  TriangleAlert,
  UploadCloud,
  Utensils,
  Wallet,
  X,
  type LucideIcon,
} from "lucide-react";
import type { BucketCategory } from "../types";

// --------------------------------------------------------------------------
// Named registry — maps string icon names to components.
// Used for string-based lookups (e.g. from backend `icon_name` fields).
// Falls back to Circle for unknown names.
// --------------------------------------------------------------------------

const ICON_REGISTRY: Record<string, LucideIcon> = {
  ArrowLeftRight,
  BarChart3,
  Bed,
  Bot,
  Bus,
  Calendar,
  Camera,
  CheckCircle2,
  Circle,
  CircleAlert,
  ClipboardList,
  Compass,
  CreditCard,
  FileText,
  Fuel,
  Home,
  Image,
  Info,
  LayoutDashboard,
  ListChecks,
  Luggage,
  Map,
  MapPin,
  MessageCircle,
  MinusCircle,
  Paperclip,
  PiggyBank,
  Plane,
  Plus,
  RefreshCw,
  ScanLine,
  Settings,
  ShieldAlert,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Store,
  Ticket,
  Train,
  TrendingUp,
  TriangleAlert,
  UploadCloud,
  Utensils,
  Wallet,
  X,
};

// --------------------------------------------------------------------------
// Category → icon mapping
// --------------------------------------------------------------------------

export const CATEGORY_ICON_MAP: Record<BucketCategory, LucideIcon> = {
  food: Utensils,
  transport: Train,
  accommodation: Bed,
  activities: Ticket,
  shopping: ShoppingBag,
  emergency: ShieldAlert,
  other: Sparkles,
};

// --------------------------------------------------------------------------
// Components
// --------------------------------------------------------------------------

interface IconProps {
  name: string;
  className?: string;
}

/** Generic icon lookup by name string. Falls back to Circle. */
export function Icon({ name, className = "h-4 w-4" }: IconProps) {
  const Component = ICON_REGISTRY[name] ?? Circle;
  return <Component className={className} aria-hidden />;
}

interface CategoryIconProps {
  category: string;
  className?: string;
}

/** Renders the correct lucide icon for a budget category string. */
export function CategoryIcon({ category, className = "h-4 w-4" }: CategoryIconProps) {
  const Component = CATEGORY_ICON_MAP[category as BucketCategory] ?? Sparkles;
  return <Component className={className} aria-hidden />;
}
