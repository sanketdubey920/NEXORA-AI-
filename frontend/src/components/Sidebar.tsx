"use client";

import React, { useState } from "react";
import { motion } from "framer-motion";
import {
  Check,
  FileCheck2,
  FileText,
  LogOut,
  MessageSquare,
  Mic,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Search,
  Settings,
  Sparkles,
  Sun,
  Trash2,
  UserCircle2,
  X,
} from "lucide-react";
import type { Conversation, User } from "@/lib/api";
import { NexoraLogo } from "./NexoraLogo";

export type NavSection =
  | "chat"
  | "resumes"
  | "interview"
  | "mock_interview"
  | "ats_checker"
  | "profile"
  | "settings";

interface SidebarProps {
  user: User;
  activeSection: NavSection;
  onSelectSection: (section: NavSection) => void;
  conversations: Conversation[];
  activeConversationId: string | null;
  onSelectConversation: (id: string) => void;
  onSearchConversations: (query: string) => void;
  onRenameConversation: (id: string, title: string) => Promise<void>;
  onDeleteConversation: (id: string) => Promise<void>;
  onNewChat: () => void;
  onLogout: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
  theme: "light" | "dark";
  onToggleTheme: () => void;
}

const NAV_ITEMS: {
  id: NavSection;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  { id: "resumes", label: "Resume Library", icon: FileText },
  { id: "interview", label: "Interview Preparation", icon: Sparkles },
  { id: "mock_interview", label: "Mock Interviews", icon: Mic },
  { id: "ats_checker", label: "ATS Checker", icon: FileCheck2 },
  { id: "profile", label: "Career Profile", icon: UserCircle2 },
  { id: "settings", label: "Settings", icon: Settings },
];

export function Sidebar({
  user,
  activeSection,
  onSelectSection,
  conversations,
  activeConversationId,
  onSelectConversation,
  onSearchConversations,
  onRenameConversation,
  onDeleteConversation,
  onNewChat,
  onLogout,
  mobileOpen,
  onCloseMobile,
  collapsed,
  onToggleCollapse,
  theme,
  onToggleTheme,
}: SidebarProps) {
  const [searchQuery, setSearchQuery] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");

  const handleSearchChange = (val: string) => {
    setSearchQuery(val);
    onSearchConversations(val);
  };

  const submitRename = async (id: string) => {
    const trimmed = editingTitle.trim();
    if (trimmed) {
      await onRenameConversation(id, trimmed);
    }
    setEditingId(null);
  };

  if (collapsed) {
    return (
      <aside className="hidden lg:flex w-15 flex-col items-center border-r border-slate-200/80 bg-slate-50/80 py-3.5 backdrop-blur-sm dark:border-slate-800 dark:bg-slate-900/90">
        <button
          type="button"
          onClick={onToggleCollapse}
          className="mb-3 rounded-lg p-2 text-slate-500 transition hover:bg-slate-200/80 dark:hover:bg-slate-800"
          title="Expand sidebar"
          aria-label="Expand sidebar"
        >
          <PanelLeftOpen className="h-4 w-4" />
        </button>
        <button
          type="button"
          onClick={onNewChat}
          className="mb-4 rounded-xl border border-slate-200 bg-white p-2 text-indigo-600 shadow-xs transition hover:scale-105 hover:bg-indigo-50 dark:border-slate-700 dark:bg-slate-800 dark:text-indigo-400"
          title="New Chat"
        >
          <Plus className="h-4 w-4" />
        </button>
        <div className="flex-1 space-y-1.5">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => onSelectSection(id)}
              title={label}
              className={`flex rounded-xl p-2.5 transition ${
                activeSection === id
                  ? "bg-indigo-600 text-white shadow-xs"
                  : "text-slate-500 hover:bg-slate-200/70 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800"
              }`}
            >
              <Icon className="h-4 w-4" />
            </button>
          ))}
        </div>
        <div className="flex flex-col items-center gap-1.5">
          <button
            type="button"
            onClick={onToggleTheme}
            className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-200 dark:hover:bg-slate-800"
            title="Toggle theme"
            aria-label="Toggle theme"
          >
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
          <button
            type="button"
            onClick={onLogout}
            className="rounded-lg p-2 text-slate-500 transition hover:bg-rose-50 hover:text-rose-600 dark:hover:bg-rose-950/40"
            title="Sign out"
            aria-label="Sign out"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </aside>
    );
  }

  return (
    <>
      {mobileOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-950/50 backdrop-blur-xs lg:hidden"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}

        <aside
        className={`fixed inset-y-0 left-0 z-40 flex h-dvh max-h-dvh w-72 shrink-0 flex-col overflow-hidden border-r border-slate-200/80 bg-slate-50/90 transition-transform duration-200 dark:border-slate-800 dark:bg-slate-900/95 lg:static lg:translate-x-0 ${
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        {/* Brand Header */}
        <div className="flex shrink-0 items-center justify-between px-4 py-3">
          <div className="flex items-center gap-2.5">
            <NexoraLogo size="md" />
            <div>
              <span className="block text-sm font-semibold tracking-tight text-slate-900 dark:text-slate-100">
                NEXORA AI
              </span>
              <span className="block text-[16px] font-medium text-slate-500 dark:text-slate-400">
                Career Partner
              </span>
            </div>
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={onToggleCollapse}
              className="hidden rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-200/80 hover:text-slate-700 lg:inline-flex dark:hover:bg-slate-800 dark:hover:text-slate-200"
              title="Collapse sidebar"
              aria-label="Collapse sidebar"
            >
              <PanelLeftClose className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={onCloseMobile}
              className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-200 lg:hidden dark:hover:bg-slate-800"
              aria-label="Close sidebar"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* New Chat Button */}
        <div className="shrink-0 px-3 pb-2">
          <button
            type="button"
            onClick={() => {
              onNewChat();
              onCloseMobile();
            }}
            className="flex w-full items-center justify-between rounded-xl border border-slate-200/90 bg-white px-3.5 py-2.5 text-sm font-medium text-slate-800 shadow-xs transition hover:border-indigo-300 hover:bg-indigo-50/40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100 dark:hover:border-indigo-700"
          >
            <span className="flex items-center gap-2">
              <Plus className="h-4 w-4 text-indigo-600 dark:text-indigo-400" />
              New Chat
            </span>
            <kbd className="hidden rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[16px] text-slate-400 sm:inline dark:bg-slate-700">
              AI
            </kbd>
          </button>
        </div>

        {/* Navigation */}
        <nav className="shrink-0 space-y-0.5 px-2.5" aria-label="Workspace navigation">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
            const active = activeSection === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => {
                  onSelectSection(id);
                  onCloseMobile();
                }}
                className={`relative flex w-full items-center gap-2.5 rounded-xl px-3 py-1.5 text-left text-[15px] transition ${
                  active
                    ? "font-medium text-indigo-700 dark:text-indigo-300"
                    : "text-slate-600 hover:bg-slate-200/60 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800/70 dark:hover:text-slate-200"
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="activeNavPill"
                    transition={{ type: "spring", stiffness: 380, damping: 32 }}
                    className="absolute inset-0 rounded-xl bg-indigo-50 ring-1 ring-indigo-200/70 dark:bg-indigo-950/60 dark:ring-indigo-800/60"
                  />
                )}
                <Icon className="relative z-10 h-4 w-4 shrink-0" />
                <span className="relative z-10 truncate">{label}</span>
              </button>
            );
          })}
        </nav>

        {/* Searchable Chat History */}
        <div className="mt-3 flex min-h-0 flex-1 flex-col overflow-hidden px-2.5">
          <div className="px-1 pb-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => handleSearchChange(e.target.value)}
                placeholder="Search chats..."
                className="w-full rounded-lg border border-slate-200/90 bg-white py-1.5 pl-8 pr-2.5 text-[16px] text-slate-700 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
              />
            </div>
          </div>
          <p className="px-2.5 pb-1.5 text-[16px] font-semibold uppercase tracking-wider text-slate-400">
            Chat History
          </p>
          <div className="flex-1 overflow-y-auto pr-0.5">
            {conversations.length === 0 ? (
              <p className="px-2.5 py-2 text-[16px] text-slate-400">No conversations yet.</p>
            ) : (
              <div className="space-y-0.5">
                {conversations.map((conv) => {
                  const isSelected = activeSection === "chat" && activeConversationId === conv.id;
                  const isEditing = editingId === conv.id;
                  return (
                    <div
                      key={conv.id}
                      className={`group flex items-center gap-1 rounded-lg px-2 py-1.5 text-sm transition ${
                        isSelected
                          ? "bg-slate-200/90 font-medium text-slate-900 dark:bg-slate-800 dark:text-slate-100"
                          : "text-slate-600 hover:bg-slate-200/50 dark:text-slate-400 dark:hover:bg-slate-800/60"
                      }`}
                    >
                      {isEditing ? (
                        <div className="flex flex-1 items-center gap-1">
                          <input
                            type="text"
                            value={editingTitle}
                            onChange={(e) => setEditingTitle(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") submitRename(conv.id);
                              if (e.key === "Escape") setEditingId(null);
                            }}
                            autoFocus
                            className="w-full rounded border border-indigo-400 bg-white px-1.5 py-0.5 text-[16px] text-slate-900 dark:bg-slate-900 dark:text-slate-100"
                          />
                          <button
                            type="button"
                            onClick={() => submitRename(conv.id)}
                            className="p-0.5 text-emerald-600"
                            aria-label="Save title"
                          >
                            <Check className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ) : (
                        <>
                          <button
                            type="button"
                            onClick={() => {
                              onSelectConversation(conv.id);
                              onCloseMobile();
                            }}
                            className="flex flex-1 items-center gap-2 overflow-hidden text-left"
                          >
                            <MessageSquare className="h-3.5 w-3.5 shrink-0 opacity-60" />
                            <span className="truncate text-[16px]">{conv.title}</span>
                          </button>
                          <div className="hidden shrink-0 items-center gap-0.5 group-hover:flex">
                            <button
                              type="button"
                              onClick={() => {
                                setEditingId(conv.id);
                                setEditingTitle(conv.title);
                              }}
                              className="rounded p-1 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                              title="Rename chat"
                              aria-label="Rename chat"
                            >
                              <Pencil className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              onClick={() => onDeleteConversation(conv.id)}
                              className="rounded p-1 text-slate-400 hover:text-rose-600"
                              title="Delete chat"
                              aria-label="Delete chat"
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* User Footer */}
        <div className="shrink-0 border-t border-slate-200/80 bg-slate-50/95 p-3 dark:border-slate-800 dark:bg-slate-900/95">
          <div className="space-y-2 rounded-xl bg-white px-3 py-2.5 ring-1 ring-slate-200/80 dark:bg-slate-800/80 dark:ring-slate-700/60">
            <div className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 flex-1 items-center gap-2.5">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-[15px] font-semibold text-white">
                  {(user.full_name || user.email || "U").charAt(0).toUpperCase()}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[15px] font-semibold leading-tight text-slate-900 dark:text-slate-100">
                    {user.full_name || "User"}
                  </p>
                  <p className="truncate text-[13px] leading-tight text-slate-500 dark:text-slate-400">
                    {user.email}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={onToggleTheme}
                className="shrink-0 rounded-lg p-1.5 text-slate-500 transition hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-700"
                title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
                aria-label="Toggle theme"
              >
                {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
              </button>
            </div>
            <button
              type="button"
              onClick={onLogout}
              className="flex w-full items-center justify-center gap-2 rounded-lg border border-rose-200 bg-rose-50/80 px-3 py-1.5 text-[14px] font-semibold text-rose-700 transition hover:bg-rose-100 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300 dark:hover:bg-rose-950/70"
            >
              <LogOut className="h-4 w-4 shrink-0" />
              <span>Sign out</span>
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
