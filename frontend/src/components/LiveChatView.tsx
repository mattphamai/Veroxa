"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Bot,
  Cpu,
  FileText,
  Send,
  ShieldCheck,
  Sparkles,
  Wifi,
  X,
} from "lucide-react";
import { roxaApi, WS_BASE } from "@/lib/api";
import type {
  ActiveMode,
  ChatMessage,
  ChatRecap,
  MatchItem,
  WingmanResponse,
} from "@/lib/types";
import { Avatar } from "./Avatar";

interface LiveChatViewProps {
  matches: MatchItem[];
  selectedMatchId: string | null;
  onSelectMatch: (matchId: string) => void;
  viewerId: string;
  activeMode: ActiveMode;
  onOpenCompatibility: (targetUserId: string) => void;
}

export function LiveChatView({
  matches,
  selectedMatchId,
  onSelectMatch,
  viewerId,
  activeMode,
  onOpenCompatibility,
}: LiveChatViewProps) {
  const activeMatch =
    matches.find((m) => m.id === selectedMatchId) || matches[0] || null;

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [wsConnected, setWsConnected] = useState(false);
  const [partnerTyping, setPartnerTyping] = useState(false);
  const [moderationWarning, setModerationWarning] = useState<string | null>(
    null
  );

  // AI Wingman Drawer State
  const [wingmanOpen, setWingmanOpen] = useState(true);
  const [wingman, setWingman] = useState<WingmanResponse | null>(null);
  const [loadingWingman, setLoadingWingman] = useState(false);

  // Thread Recap State
  const [recap, setRecap] = useState<ChatRecap | null>(null);
  const [loadingRecap, setLoadingRecap] = useState(false);

  const wsRef = useRef<WebSocket | null>(null);
  const typingTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const isDating = activeMode === "dating";

  // Load initial messages & open real-time WebSocket room
  useEffect(() => {
    if (!activeMatch) return;
    let closed = false;
    setRecap(null);
    setWingman(null);
    setModerationWarning(null);
    setPartnerTyping(false);

    roxaApi
      .listMessages(viewerId, activeMatch.id)
      .then((list) => {
        if (!closed) setMessages(list);
      })
      .catch(() => {});

    const wsUrl = `${WS_BASE}/ws/chat/${activeMatch.id}?user_id=${encodeURIComponent(
      viewerId
    )}`;
    try {
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!closed) setWsConnected(true);
      };
      ws.onclose = () => {
        if (!closed) setWsConnected(false);
      };
      ws.onerror = () => {
        if (!closed) setWsConnected(false);
      };
      ws.onmessage = (evt) => {
        try {
          const payload = JSON.parse(evt.data);
          if (payload.type === "message" && payload.message) {
            const incoming = payload.message as ChatMessage;
            setMessages((prev) =>
              prev.some((m) => m.id === incoming.id)
                ? prev
                : [...prev, incoming]
            );
            setPartnerTyping(false);
          } else if (
            payload.type === "typing" &&
            payload.user_id !== viewerId
          ) {
            setPartnerTyping(Boolean(payload.is_typing));
          } else if (payload.type === "moderation_blocked") {
            setModerationWarning(
              `Roxa Safety Moderation Agent blocked message: ${payload.reason}`
            );
          }
        } catch {
          // ignore malformed event
        }
      };
    } catch {
      setWsConnected(false);
    }

    return () => {
      closed = true;
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [activeMatch?.id, viewerId]);

  // Auto-scroll on new messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, partnerTyping]);

  // Load Wingman suggestions when Wingman drawer is open
  useEffect(() => {
    if (!activeMatch || !wingmanOpen) return;
    let cancelled = false;
    async function fetchWingman() {
      try {
        setLoadingWingman(true);
        const res = await roxaApi.getWingman(
          viewerId,
          activeMatch!.partner.user_id,
          activeMatch!.id
        );
        if (!cancelled) setWingman(res);
      } catch {
        // ignore
      } finally {
        if (!cancelled) setLoadingWingman(false);
      }
    }
    fetchWingman();
    return () => {
      cancelled = true;
    };
  }, [activeMatch?.id, viewerId, wingmanOpen]);

  function handleInputChange(value: string) {
    setDraft(value);
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({ type: "typing", is_typing: value.length > 0 })
      );
      if (typingTimeoutRef.current) clearTimeout(typingTimeoutRef.current);
      typingTimeoutRef.current = setTimeout(() => {
        if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
          wsRef.current.send(
            JSON.stringify({ type: "typing", is_typing: false })
          );
        }
      }, 1800);
    }
  }

  async function sendText(content: string, isAiIcebreaker = false) {
    if (!activeMatch || !content.trim()) return;
    setModerationWarning(null);
    const trimmed = content.trim();

    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(
        JSON.stringify({
          type: "message",
          content: trimmed,
          is_ai_icebreaker: isAiIcebreaker,
        })
      );
      setDraft("");
      return;
    }

    // Graceful HTTP fallback if WS disconnected
    try {
      const saved = await roxaApi.sendMessageRest(
        viewerId,
        activeMatch.id,
        trimmed,
        isAiIcebreaker
      );
      setMessages((prev) =>
        prev.some((m) => m.id === saved.id) ? prev : [...prev, saved]
      );
      setDraft("");
    } catch (err) {
      setModerationWarning(
        err instanceof Error ? err.message : "Message blocked by Safety Guard"
      );
    }
  }

  async function handleRecap() {
    if (!activeMatch) return;
    try {
      setLoadingRecap(true);
      const res = await roxaApi.recapChat(viewerId, activeMatch.id);
      setRecap(res);
    } catch {
      // ignore
    } finally {
      setLoadingRecap(false);
    }
  }

  if (!activeMatch) {
    return (
      <div className="glass-panel rounded-3xl p-12 text-center">
        <p className="text-sm text-zinc-400">
          No active sparks yet — head to Vibe Feed or AI Matchmaker to spark a
          conversation!
        </p>
      </div>
    );
  }

  return (
    <div className="grid min-h-[72vh] gap-4 lg:grid-cols-12">
      {/* Left Match Thread List */}
      <div className="glass-panel flex flex-col rounded-3xl p-3.5 lg:col-span-4">
        <div className="mb-3 flex items-center justify-between px-2">
          <h2 className="text-sm font-bold text-white">Active Connections</h2>
          <span className="rounded-full bg-white/10 px-2 py-0.5 text-[11px] text-zinc-300">
            {matches.length}
          </span>
        </div>

        <div className="space-y-1.5 overflow-y-auto">
          {matches.map((m) => {
            const selected = m.id === activeMatch.id;
            return (
              <button
                key={m.id}
                onClick={() => onSelectMatch(m.id)}
                className={`flex w-full items-center gap-3 rounded-2xl p-3 text-left transition ${
                  selected
                    ? "bg-white/10 ring-1 ring-white/20"
                    : "hover:bg-white/[0.04]"
                }`}
              >
                <Avatar
                  src={m.partner.avatar_url}
                  name={m.partner.display_name}
                  online={m.partner.online}
                  size="md"
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-1">
                    <span className="truncate text-sm font-semibold text-white">
                      {m.partner.display_name}
                    </span>
                    <span className="shrink-0 rounded-full bg-rose-500/15 px-2 py-0.5 text-[10px] font-semibold text-rose-300">
                      {m.vibe_score}%
                    </span>
                  </div>
                  <p className="mt-0.5 truncate text-xs text-zinc-400">
                    {m.last_message_preview ||
                      `Matched in ${m.mode} mode • Say hi!`}
                  </p>
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Right Active WebSocket Chat Room + AI Wingman Coach */}
      <div className="glass-panel flex flex-col overflow-hidden rounded-3xl lg:col-span-8">
        {/* Chat Room Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.08] bg-white/[0.02] px-5 py-3.5">
          <div className="flex items-center gap-3">
            <Avatar
              src={activeMatch.partner.avatar_url}
              name={activeMatch.partner.display_name}
              online={activeMatch.partner.online}
              size="md"
            />
            <div>
              <div className="flex items-center gap-2">
                <span className="font-bold text-white">
                  {activeMatch.partner.display_name}
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                    wsConnected
                      ? "bg-emerald-500/15 text-emerald-300"
                      : "bg-zinc-700/50 text-zinc-400"
                  }`}
                >
                  <Wifi className="h-2.5 w-2.5" />
                  {wsConnected ? "WS Live" : "REST Mode"}
                </span>
              </div>
              <div className="text-xs text-zinc-400">
                {activeMatch.partner.neighborhood} •{" "}
                {activeMatch.partner.status_text}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={handleRecap}
              disabled={loadingRecap}
              className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-white/10"
            >
              <FileText className="h-3.5 w-3.5 text-cyan-400" />
              {loadingRecap ? "Recapping..." : "Catch Me Up"}
            </button>
            <button
              onClick={() =>
                onOpenCompatibility(activeMatch.partner.user_id)
              }
              className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-white/10"
            >
              <Sparkles className="h-3.5 w-3.5 text-rose-400" />
              {activeMatch.vibe_score}% Vibe
            </button>
            <button
              onClick={() => setWingmanOpen((o) => !o)}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                wingmanOpen
                  ? "border-violet-400/40 bg-violet-500/20 text-violet-200"
                  : "border-white/10 bg-white/[0.04] text-zinc-300"
              }`}
            >
              <Bot className="h-3.5 w-3.5" />
              AI Wingman
            </button>
          </div>
        </div>

        {/* Optional Chat Recap Banner */}
        {recap && (
          <div className="border-b border-cyan-500/20 bg-cyan-500/10 px-5 py-3 text-xs text-cyan-100">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-cyan-300">
                ⚡ Vibe &amp; Logistics Recap ({recap.message_count} msgs •{" "}
                {recap.provider})
              </span>
              <button
                onClick={() => setRecap(null)}
                className="text-cyan-300 hover:text-white"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <p className="mt-1 whitespace-pre-line leading-relaxed">
              {recap.summary}
            </p>
          </div>
        )}

        {/* Safety Moderation Alert Banner */}
        {moderationWarning && (
          <div className="flex items-center justify-between gap-2 border-b border-rose-500/30 bg-rose-500/15 px-5 py-2.5 text-xs text-rose-200">
            <span className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />
              {moderationWarning}
            </span>
            <button onClick={() => setModerationWarning(null)}>
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {/* Messages Stream */}
        <div className="flex-1 space-y-3 overflow-y-auto p-5 max-h-[380px]">
          {messages.map((msg) => {
            const mine = msg.sender_id === viewerId;
            return (
              <div
                key={msg.id}
                className={`flex flex-col ${
                  mine ? "items-end" : "items-start"
                }`}
              >
                <div
                  className={`max-w-[82%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
                    mine
                      ? isDating
                        ? "bg-gradient-to-r from-rose-500 to-fuchsia-600 text-white"
                        : "bg-gradient-to-r from-cyan-500 to-violet-600 text-white"
                      : "border border-white/10 bg-white/[0.06] text-zinc-100"
                  }`}
                >
                  {msg.content}
                </div>
                {msg.is_ai_icebreaker && (
                  <span className="mt-1 text-[10px] text-violet-300">
                    ✨ Sent via AI Wingman
                  </span>
                )}
              </div>
            );
          })}

          {partnerTyping && (
            <div className="inline-flex items-center gap-2 rounded-2xl border border-white/10 bg-white/[0.04] px-3.5 py-2 text-xs text-zinc-300">
              <span className="flex gap-1">
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-zinc-400" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-zinc-400 [animation-delay:0.15s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-zinc-400 [animation-delay:0.3s]" />
              </span>
              {activeMatch.partner.display_name.split(" ")[0]} is typing...
            </div>
          )}
          <div ref={messagesEndRef} />
        </div>

        {/* Collapsible AI Wingman / Icebreaker Coach Drawer */}
        {wingmanOpen && (
          <div className="border-t border-violet-500/25 bg-gradient-to-b from-violet-950/35 to-[#0D0D15] px-5 py-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-violet-200">
                <Bot className="h-4 w-4 text-violet-400" />
                AI Wingman Coach (Grounded in {activeMatch.partner.display_name.split(" ")[0]}&apos;s Posts)
              </div>
              {wingman && (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-400/30 bg-emerald-500/10 px-2.5 py-0.5 text-[10px] font-medium text-emerald-300">
                  <ShieldCheck className="h-3 w-3" />
                  Safety Agent: {wingman.moderation.decision.toUpperCase()}
                </span>
              )}
            </div>

            {loadingWingman ? (
              <p className="mt-2 text-xs text-zinc-400">
                Running LangGraph Icebreaker → Safety Moderation nodes...
              </p>
            ) : wingman ? (
              <div className="mt-2.5 space-y-2">
                <div className="grid gap-2 sm:grid-cols-3">
                  {wingman.icebreakers.options.map((opt, idx) => (
                    <div
                      key={idx}
                      className="flex flex-col justify-between rounded-2xl border border-white/10 bg-black/40 p-3 transition hover:border-violet-400/40"
                    >
                      <div>
                        <div className="flex items-center justify-between gap-1">
                          <span className="rounded-md bg-violet-500/20 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-violet-300">
                            {opt.style.replace("_", " ")}
                          </span>
                        </div>
                        <p className="mt-1.5 text-xs leading-relaxed text-zinc-200">
                          &ldquo;{opt.message}&rdquo;
                        </p>
                      </div>
                      <div className="mt-2.5 flex items-center justify-between gap-1.5 border-t border-white/[0.06] pt-2">
                        <button
                          type="button"
                          onClick={() => setDraft(opt.message)}
                          className="text-[11px] font-medium text-zinc-400 hover:text-white"
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          onClick={() => sendText(opt.message, true)}
                          className="rounded-lg bg-violet-500/25 px-2.5 py-1 text-[11px] font-semibold text-violet-200 hover:bg-violet-500/40"
                        >
                          Send 1-Tap →
                        </button>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400">
                  <span>💡 Tip: {wingman.icebreakers.wingman_tip}</span>
                  <span className="inline-flex items-center gap-1 text-[10px] text-zinc-500">
                    <Cpu className="h-3 w-3" />
                    {wingman.routing
                      .map((r) => `${r.node.split("_")[0]}:${r.provider}`)
                      .join(" → ")}
                  </span>
                </div>
              </div>
            ) : null}
          </div>
        )}

        {/* Message Input Composer */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendText(draft, false);
          }}
          className="flex items-center gap-2 border-t border-white/[0.08] bg-[#0B0B11] p-3.5"
        >
          <input
            type="text"
            value={draft}
            onChange={(e) => handleInputChange(e.target.value)}
            placeholder={`Message ${activeMatch.partner.display_name.split(" ")[0]}...`}
            className="flex-1 rounded-2xl border border-white/10 bg-white/[0.04] px-4 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-white/25 focus:outline-none"
          />
          <button
            type="submit"
            disabled={!draft.trim()}
            aria-label="Send message"
            className={`flex h-10 w-10 items-center justify-center rounded-2xl text-white shadow transition disabled:opacity-40 ${
              isDating
                ? "bg-gradient-to-r from-rose-500 to-fuchsia-600"
                : "bg-gradient-to-r from-cyan-500 to-violet-600"
            }`}
          >
            <Send className="h-4 w-4" />
          </button>
        </form>
      </div>
    </div>
  );
}
