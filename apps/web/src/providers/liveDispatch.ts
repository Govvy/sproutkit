/** Channel names the inbox components subscribe to. */
export const liveChannels = {
  notifications: "resources/notifications",
  conversations: "resources/conversations",
  conversationMessages: (conversationId: string) =>
    `resources/conversations/${conversationId}/messages`,
} as const;

export type LiveEmit = (channel: string, type: string, data: unknown) => void;

/** Maps a socket event to the channels whose subscribers receive it. */
export function dispatch(event: string, data: unknown, emit: LiveEmit): void {
  if (event === "notification.created") {
    emit(liveChannels.notifications, "created", data);
  } else if (event === "message.created") {
    const conversationId = (data as { conversation_id?: string } | undefined)?.conversation_id;
    emit(liveChannels.conversations, "updated", data);
    if (conversationId) {
      emit(liveChannels.conversationMessages(conversationId), "created", data);
      emit("resources/messages", "created", data);
    }
  } else if (event === "conversation.renamed") {
    emit(liveChannels.conversations, "updated", data);
  } else {
    // The prefix keeps a project event name from colliding with a template channel.
    emit(`events/${event}`, "updated", data);
  }
}
