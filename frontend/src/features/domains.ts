import { Car, Droplets, Lightbulb, Waves, Zap, type LucideIcon } from "lucide-react";

export const DOMAINS: { code: string; name: string; description: string; icon: LucideIcon }[] = [
  { code: "roads", name: "Roads", description: "Potholes, damaged surfaces, broken curbs and cave-ins", icon: Car },
  { code: "water_supply", name: "Water Supply", description: "Leaks, burst pipes, low pressure and contamination", icon: Droplets },
  { code: "drainage", name: "Drainage", description: "Flooding, blocked drains and overflowing sewers", icon: Waves },
  { code: "streetlights", name: "Streetlights", description: "Outages, flickering lights and damaged poles", icon: Lightbulb },
  { code: "electricity", name: "Electricity", description: "Hanging wires, damaged poles and open junction boxes", icon: Zap },
];