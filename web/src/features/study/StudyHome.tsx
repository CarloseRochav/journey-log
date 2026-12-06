import { AddTopicForm } from "./AddTopicForm";

export function StudyHome() {
  return (
    <>
      <h1 className="text-2xl font-semibold">Study</h1>
      <p className="mt-2 text-muted">
        Fields, topics and subtopics, such as Networking › Transport layer › TCP
        handshake. Pick one in the list, or add a field.
      </p>
      <div className="mt-6">
        <AddTopicForm parentId={null} label="Add a field" />
      </div>
    </>
  );
}
