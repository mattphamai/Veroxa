"use client";

import React, { useState } from "react";
import {
  CalendarHeart,
  ChevronDown,
  Compass,
  Flame,
  MessageCircleHeart,
  Mic,
  Plus,
  Sparkles,
  Zap,
} from "lucide-react";
import type { ActiveMode, Profile } from "@/lib/types";
import { Avatar } from "./Avatar";

export type NavTab = "feed" | "discover" | "hangouts" | "chat";

interface NavigationShellProps {
  mode: ActiveMode;
  onModeChange: (mode: ActiveMode) => void;
  activeTab: NavTab;
  onTabChange: (tab: NavTab) => void;
  viewer: Profile | null;
  personas: Profile[];
  onSwitchPersona: (userId: string) => void;
  onOpenComposer: () => void;
  onOpenVoiceOnboarding?: () => void;
  unreadMatchesCount: number;
  children: React.ReactNode;
}

export function NavigationShell({
  mode,
  onModeChange,
  activeTab,
  onTabChange,
  viewer,
  personas,
  onSwitchPersona,
  onOpenComposer,
  onOpenVoiceOnboarding,
  unreadMatchesCount,
  children,
}: NavigationShellProps) {
  const [personaOpen, setPersonaOpen] = useState(false);
  const isDating = mode === "dating";

  const navItems: {
    id: NavTab;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    badge?: number;
  }[] = [
    { id: "discover", label: "Daily Slate", icon: Compass },
    { id: "feed", label: "Vibe Feed", icon: Flame },
    { id: "hangouts", label: "Local Hangouts", icon: CalendarHeart },
    {
      id: "chat",
      label: "Live Chat",
      icon: MessageCircleHeart,
      badge: unreadMatchesCount,
    },
  ];

  return (
    <div className="relative min-h-screen bg-[#07070A] text-zinc-100">
      {/* Ambient Dual-Mode Background Glow */}
      <div className="pointer-events-none fixed inset-0 overflow-hidden">
        <div
          className={`absolute -top-40 left-1/2 h-[480px] w-[760px] -translate-x-1/2 rounded-full blur-[135px] transition-all duration-700 ${
            isDating
              ? "bg-gradient-to-r from-rose-500/20 via-fuchsia-600/15 to-amber-500/10"
              : "bg-gradient-to-r from-cyan-500/20 via-violet-600/15 to-emerald-500/10"
          }`}
        />
      </div>

      <div className="relative mx-auto flex min-h-screen max-w-7xl">
        {/* Desktop Left Sidebar */}
        <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col justify-between border-r border-white/[0.07] bg-[#09090E]/80 p-5 backdrop-blur-2xl md:flex">
          <div className="space-y-7">
            {/* Brand Logo */}
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div
                  className={`flex h-9 w-9 items-center justify-center rounded-xl shadow-lg transition-all duration-500 ${
                    isDating
                      ? "bg-gradient-to-br from-rose-500 to-fuchsia-600 shadow-rose-500/25"
                      : "bg-gradient-to-br from-cyan-400 to-violet-600 shadow-cyan-500/25"
                  }`}
                >
                  <Sparkles className="h-5 w-5 text-white" />
                </div>
                <div>
                  <span className="text-xl font-bold tracking-tight text-white">
                    roxa
                  </span>
                  <span className="ml-1.5 rounded-md border border-white/10 bg-white/5 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-zinc-400">
                    3.0 voice
                  </span>
                </div>
              </div>
            </div>

            {/* Primary Nav */}
            <nav className="space-y-1.5">
              {navItems.map((item) => {
                const Icon = item.icon;
                const active = activeTab === item.id;
                return (
                  <button
                    key={item.id}
                    onClick={() => onTabChange(item.id)}
                    className={`group flex w-full items-center justify-between rounded-2xl px-3.5 py-3 text-sm font-medium transition-all ${
                      active
                        ? isDating
                          ? "bg-gradient-to-r from-rose-500/20 to-fuchsia-500/10 text-white ring-1 ring-rose-500/30"
                          : "bg-gradient-to-r from-cyan-500/20 to-violet-500/10 text-white ring-1 ring-cyan-400/30"
                        : "text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-200"
                    }`}
                  >
                    <span className="flex items-center gap-3">
                      <Icon
                        className={`h-4 w-4 transition-colors ${
                          active
                            ? isDating
                              ? "text-rose-400"
                              : "text-cyan-400"
                            : "text-zinc-500 group-hover:text-zinc-300"
                        }`}
                      />
                      {item.label}
                    </span>
                    {item.badge ? (
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                          isDating
                            ? "bg-rose-500/20 text-rose-300"
                            : "bg-cyan-500/20 text-cyan-300"
                        }`}
                      >
                        {item.badge}
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </nav>

            {/* Zero-Typing Voice Interview + Drop Vibe CTAs */}
            <div className="space-y-2">
              {onOpenVoiceOnboarding && (
                <button
                  onClick={onOpenVoiceOnboarding}
                  className="flex w-full items-center justify-center gap-2 rounded-2xl border border-emerald-400/35 bg-emerald-500/15 px-4 py-2.5 text-xs font-bold text-emerald-200 transition hover:bg-emerald-500/25"
                >
                  <Mic className="h-3.5 w-3.5 text-emerald-300" />
                  Voice Vibe Interview
                </button>
              )}
              <button
                onClick={onOpenComposer}
                className={`flex w-full items-center justify-center gap-2 rounded-2xl px-4 py-3 text-sm font-semibold text-white shadow-lg transition-all hover:scale-[1.01] active:scale-[0.99] ${
                  isDating
                    ? "bg-gradient-to-r from-rose-500 via-pink-500 to-fuchsia-600 shadow-rose-500/25"
                    : "bg-gradient-to-r from-cyan-500 via-blue-500 to-violet-600 shadow-cyan-500/25"
                }`}
              >
                <Plus className="h-4 w-4" />
                Drop Vibe / Hangout
              </button>
            </div>
          </div>

          {/* Active Persona Switcher */}
          {viewer && (
            <div className="relative">
              {personaOpen && (
                <div className="glass-elevated absolute bottom-full left-0 mb-2 w-full rounded-2xl p-1.5 z-50">
                  <div className="px-2.5 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-zinc-400">
                    Switch Demo Persona (Live WS)
                  </div>
                  <div className="max-h-60 overflow-y-auto space-y-0.5">
                    {personas.map((p) => (
                      <button
                        key={p.user_id}
                        onClick={() => {
                          onSwitchPersona(p.user_id);
                          setPersonaOpen(false);
                        }}
                        className={`flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left text-xs transition ${
                          p.user_id === viewer.user_id
                            ? "bg-white/10 text-white font-semibold"
                            : "text-zinc-300 hover:bg-white/5"
                        }`}
                      >
                        <Avatar
                          src={p.avatar_url}
                          name={p.display_name}
                          online={p.online}
                          size="sm"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="truncate">{p.display_name}</div>
                          <div className="truncate text-[10px] text-zinc-400">
                            {p.neighborhood} • {p.current_mode}
                          </div>
                        </div>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <button
                onClick={() => setPersonaOpen((o) => !o)}
                className="glass-panel flex w-full items-center gap-3 rounded-2xl p-2.5 text-left transition hover:border-white/20"
              >
                <Avatar
                  src={viewer.avatar_url}
                  name={viewer.display_name}
                  online={true}
                  size="sm"
                />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs font-semibold text-white">
                    {viewer.display_name}
                  </div>
                  <div className="truncate text-[11px] text-zinc-400">
                    {viewer.handle}
                  </div>
                </div>
                <ChevronDown className="h-4 w-4 text-zinc-400" />
              </button>
            </div>
          )}
        </aside>

        {/* Main Content Column */}
        <div className="flex min-w-0 flex-1 flex-col pb-24 md:pb-10">
          {/* Sticky Top Command Bar with Dual-Mode Toggle */}
          <header className="sticky top-0 z-30 border-b border-white/[0.07] bg-[#07070A]/80 px-4 py-3 backdrop-blur-2xl sm:px-7">
            <div className="flex items-center justify-between gap-3">
              {/* Mobile Logo */}
              <div className="flex items-center gap-2 md:hidden">
                <div
                  className={`flex h-8 w-8 items-center justify-center rounded-xl ${
                    isDating
                      ? "bg-gradient-to-br from-rose-500 to-fuchsia-600"
                      : "bg-gradient-to-br from-cyan-400 to-violet-600"
                  }`}
                >
                  <Sparkles className="h-4 w-4 text-white" />
                </div>
                <span className="text-lg font-bold tracking-tight text-white">
                  roxa
                </span>
              </div>

              {/* Dual-Mode Discovery Segmented Toggle ("Dating" vs "Social") */}
              <div className="mx-auto flex items-center rounded-full border border-white/10 bg-[#101017] p-1 shadow-inner">
                <button
                  onClick={() => onModeChange("dating")}
                  className={`flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold transition-all duration-300 sm:px-5 ${
                    isDating
                      ? "bg-gradient-to-r from-rose-500 to-fuchsia-600 text-white shadow-md shadow-rose-500/30"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Flame className="h-3.5 w-3.5" />
                  Dating Mode
                </button>
                <button
                  onClick={() => onModeChange("social")}
                  className={`flex items-center gap-1.5 rounded-full px-4 py-1.5 text-xs font-semibold transition-all duration-300 sm:px-5 ${
                    !isDating
                      ? "bg-gradient-to-r from-cyan-500 to-violet-600 text-white shadow-md shadow-cyan-500/30"
                      : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Zap className="h-3.5 w-3.5" />
                  Social Mode
                </button>
              </div>

              {/* Mobile Actions: Voice Interview + Composer + Persona */}
              <div className="flex items-center gap-2 md:hidden">
                {onOpenVoiceOnboarding && (
                  <button
                    onClick={onOpenVoiceOnboarding}
                    aria-label="Voice Vibe Interview"
                    className="flex h-8 w-8 items-center justify-center rounded-full border border-emerald-400/40 bg-emerald-500/20 text-emerald-200"
                  >
                    <Mic className="h-4 w-4" />
                  </button>
                )}
                <button
                  onClick={onOpenComposer}
                  aria-label="Drop Vibe"
                  className={`flex h-8 w-8 items-center justify-center rounded-full text-white ${
                    isDating
                      ? "bg-gradient-to-r from-rose-500 to-fuchsia-600"
                      : "bg-gradient-to-r from-cyan-500 to-violet-600"
                  }`}
                >
                  <Plus className="h-4 w-4" />
                </button>
                {viewer && (
                  <select
                    aria-label="Switch persona"
                    value={viewer.user_id}
                    onChange={(e) => onSwitchPersona(e.target.value)}
                    className="max-w-[105px] truncate rounded-full border border-white/10 bg-[#12121A] px-2.5 py-1 text-xs text-zinc-200"
                  >
                    {personas.map((p) => (
                      <option key={p.user_id} value={p.user_id}>
                        {p.display_name.split(" ")[0]}
                      </option>
                    ))}
                  </select>
                )}
              </div>

              {/* Desktop live mode caption */}
              <div className="hidden items-center gap-2 text-xs text-zinc-400 lg:flex">
                <span
                  className={`h-2 w-2 rounded-full ${
                    isDating ? "bg-rose-400" : "bg-cyan-400"
                  } animate-pulse`}
                />
                {isDating
                  ? "Showing singles & romantic chemistry"
                  : "Showing local crews & open hangouts"}
              </div>
            </div>
          </header>

          {/* Main Dynamic Page View */}
          <main className="flex-1 px-4 py-6 sm:px-7">{children}</main>
        </div>
      </div>

      {/* Mobile Floating Glass Bottom Navigation Bar */}
      <nav className="fixed bottom-3 left-3 right-3 z-40 flex items-center justify-around rounded-2xl border border-white/15 bg-[#101018]/90 px-2 py-2 shadow-2xl backdrop-blur-2xl md:hidden">
        {navItems.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              onClick={() => onTabChange(item.id)}
              className={`relative flex flex-col items-center gap-1 rounded-xl px-3 py-1.5 text-[11px] font-medium transition ${
                active
                  ? isDating
                    ? "text-rose-400"
                    : "text-cyan-400"
                  : "text-zinc-400"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{item.label.split(" ")[0]}</span>
              {item.badge ? (
                <span className="absolute right-1.5 top-1 h-2 w-2 rounded-full bg-rose-500" />
              ) : null}
            </button>
          );
        })}
      </nav>
    </div>
  );
}
