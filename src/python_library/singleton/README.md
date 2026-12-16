# singleton

Singleton 패턴을 제공하는 패키지.
`python_library` 내의 `AppConfig`, `BaseConfLogger`, `AppCategory` 등이 이를 상속한다.

## 클래스 구조

```
Singleton
  instance(*args, **kwargs) -> Self
  reset() -> None   # 테스트 전용
```

---

## 사용법

`Singleton`을 상속하고, 반드시 `.instance()`로 접근한다.

```python
from python_library.singleton.singleton import Singleton

class MyConfig(Singleton):
    def __init__(self):
        self.value = 42

config1 = MyConfig.instance()
config2 = MyConfig.instance()
assert config1 is config2  # True — 동일 인스턴스
```

---

## 설계 의도

`instance()`가 만든 인스턴스는 호출한 클래스의 클래스 변수 `__instance`에 저장된다.
다만 이 변수는 상속되므로, 자기 인스턴스를 아직 만들지 않은 하위 클래스는 상위 클래스의 값을 읽는다.
최초 `instance()` 호출 시 인스턴스를 생성하고 이후에는 동일 인스턴스를 반환한다.

```python
class Singleton:
    __instance = None

    @classmethod
    def instance(cls, *args, **kargs):
        if cls.__instance is None:
            cls.__instance = cls(*args, **kargs)
        return cls.__instance
```

---

## 주의: 직접 생성 금지

`MyConfig()` 처럼 직접 생성하면 Singleton을 우회한다.
반드시 `MyConfig.instance()`로만 접근한다.

---

## 주의: 테스트에서 리셋

테스트 간 Singleton 상태를 초기화하려면 `reset()`을 호출한다.
호출한 클래스의 인스턴스를 비우며, 다음 `instance()` 호출이 새 인스턴스를 만든다.
인스턴스는 상속되는 클래스 속성에 저장되므로, 자기 인스턴스를 아직 만들지 않은 하위 클래스도 상위 클래스의 `reset()` 영향을 받는다.

```python
AppLogger.reset()
AppLogger.set_config("./tests/logging_json.conf", "python-library")
```

`_Singleton__instance` 같은 private 속성에 직접 대입하지 않는다.
