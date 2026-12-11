import uuid

from app.memory.service import MemoryService


class ConversationService:
    def __init__(self, memory_service=None, background_worker=None):
        self.session_id = str(uuid.uuid4())

        self.memory_service = (
            memory_service
            or MemoryService()
        )
        self.background_worker = background_worker

        self.max_messages = 20
        self.messages = []

    def add_user_message(self, content: str):
        self.messages.append({
            "role": "user",
            "content": content,
        })

        if self.background_worker is None:
            source_reference = self.memory_service.store_message(
                self.session_id,
                "user",
                content,
            )
        else:
            source_reference = self.background_worker.submit_message(
                self.session_id,
                "user",
                content,
            )

        self._trim_messages()
        return source_reference

    def add_assistant_message(self, content: str):
        self.messages.append({
            "role": "assistant",
            "content": content,
        })

        if self.background_worker is None:
            message_id = self.memory_service.store_message(
                self.session_id,
                "assistant",
                content,
            )
        else:
            receipt = self.background_worker.submit_message(
                self.session_id,
                "assistant",
                content,
            )

        self._trim_messages()
        return message_id if self.background_worker is None else receipt

    def record_experience(self, trace):
        if self.background_worker is not None:
            self.background_worker.submit_experience(trace)

    def process_user_memory(
        self,
        content: str,
        memory_manager,
        source_reference=None,
    ):
        if self.background_worker is None:
            if source_reference is None:
                memory_manager.process_message(content)
            else:
                memory_manager.process_message(
                    content,
                    source_message_id=source_reference,
                )
        else:
            self.background_worker.submit_extraction(
                content,
                source_reference=source_reference,
            )

    def wait_for_persistence(self):
        if self.background_worker is not None:
            self.background_worker.wait_for_persistence()

    def _trim_messages(self):
        if len(self.messages) > self.max_messages:
            self.messages = self.messages[-self.max_messages:]

    def get_messages(self):
        return self.messages

    def build_messages(self) -> list[dict]:
        return self.messages
