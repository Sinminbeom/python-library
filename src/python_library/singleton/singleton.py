class Singleton:
    __instance = None

    @classmethod
    def __get_instance(cls):
        return cls.__instance

    @classmethod
    def instance(cls, *args, **kargs):
        if cls.__instance is None:
            cls.__instance = cls(*args, **kargs)
        return cls.__instance

    @classmethod
    def reset(cls) -> None:
        """테스트 전용. 이 클래스의 인스턴스를 비워 다음 instance() 호출이 새로 만들게 한다."""
        cls.__instance = None
