import random
from config import THEATER_NAME, SUPPORT_CONTACT


def plural_seats(n: int) -> str:
    n_abs = abs(n)
    if 11 <= (n_abs % 100) <= 14:
        return f"{n} мест"
    last = n_abs % 10
    if last == 1:
        return f"{n} место"
    if 2 <= last <= 4:
        return f"{n} места"
    return f"{n} мест"


def plural_bookings(n: int) -> str:
    n_abs = abs(n)
    if 11 <= (n_abs % 100) <= 14:
        return f"{n} броней"
    last = n_abs % 10
    if last == 1:
        return f"{n} бронь"
    if 2 <= last <= 4:
        return f"{n} брони"
    return f"{n} броней"


UNEXPECTED_TEXT_PHRASES = [
    "🎭 Красивая импровизация! Но я лучше понимаю кнопки меню внизу — выберите нужный раздел, и я сразу помогу.",
    "✨ Похоже, этой реплики нет в моём сценарии. Нажмите на одну из кнопок меню ниже — так мы найдём общий язык за секунду!",
    "🎬 Занавес слегка дрогнул, но я не совсем понял запрос. Воспользуйтесь, пожалуйста, кнопками внизу экрана.",
    "☕ Чай заваривается, а я пока жду команду с кнопок меню ниже. Если нужен живой человек — загляните в «🆘 Помощь».",
    "📜 Интересная мысль! Правда, я специализируюсь на билетах и афише театра «{theater}». Выберите действие на клавиатуре ниже 👇",
]

UNEXPECTED_MEDIA_PHRASES = [
    "🎨 Выглядит интригующе, но пока я умею только выдавать билеты и показывать афишу. Выберите нужный пункт в меню ниже!",
    "🎭 Отличный реквизит! Жаль, на сцену его не утащить — нажмите лучше на кнопку в меню внизу.",
    "✨ Я оценил ваш творческий порыв, но для записи или отмены брони используйте кнопки меню 👇",
]

NO_SHOWS_PHRASES = [
    "🎭 Сейчас на сцене театра «{theater}» небольшой антракт — ближайшие показы скоро появятся в афише!\n\nКак только откроется новая запись, мы обязательно пришлём уведомление ✨",
    "☕ Афиша пока обновляется — актёры на репетиции! Загляните чуть позже или оставьте уведомления включёнными, чтобы не пропустить открытие записи.",
    "✨ На данный момент открытых показов нет, но сцена не будет пустовать долго. Мы оповестим вас, как только появятся новые даты!",
]

COMING_SOON_PHRASES = [
    "🚧 Раздел «{feature}» сейчас на генеральной репетиции — скоро откроем занавес и запустим его!",
    "🎭 «{feature}» ещё за кулисами: дорабатываем детали, чтобы всё работало безупречно. Совсем скоро появится!",
    "✨ Эта возможность («{feature}») пока готовится к премьере. Если нужно что-то срочно — напишите {support}.",
]

SOLD_OUT_PHRASES = [
    "😔 Аншлаг! На этот показ все места уже разобрали. Загляните в другие даты или проверьте чуть позже — иногда зрители отменяют бронь, и места снова освобождаются.",
    "🎭 Увы, зал на этот сеанс уже полон. Попробуйте выбрать другое время показа — будем рады видеть вас там!",
]

BOOKING_SUCCESS_PHRASES = [
    "🎉 Отлично! Места закреплены за вами — до встречи в зрительном зале!",
    "🎭 Бронь оформлена! Сохраните этот QR-билет и покажите его на входе.",
    "✨ Готово! Ждём вас в театре «{theater}» — будет тепло и душевно.",
]

CANCEL_SUCCESS_PHRASES = [
    "🍃 Бронь отменена, а освободившиеся места снова доступны другим зрителям. Если планы изменятся — всегда можно записаться снова!",
    "✨ Готово, мы сняли вашу бронь. Будем ждать вас на следующих показах театра «{theater}»!",
]

STALE_CALLBACK_PHRASES = [
    "⏳ Эта кнопка уже устарела. Откройте раздел заново через меню ниже.",
    "🔄 Информация успела обновиться — нажмите на нужный пункт в главном меню.",
]


def random_unexpected_text() -> str:
    return random.choice(UNEXPECTED_TEXT_PHRASES).format(theater=THEATER_NAME, support=SUPPORT_CONTACT)


def random_unexpected_media() -> str:
    return random.choice(UNEXPECTED_MEDIA_PHRASES).format(theater=THEATER_NAME, support=SUPPORT_CONTACT)


def random_no_shows() -> str:
    return random.choice(NO_SHOWS_PHRASES).format(theater=THEATER_NAME, support=SUPPORT_CONTACT)


def random_coming_soon(feature: str = "Новый раздел") -> str:
    return random.choice(COMING_SOON_PHRASES).format(
        feature=feature, theater=THEATER_NAME, support=SUPPORT_CONTACT
    )


def random_sold_out() -> str:
    return random.choice(SOLD_OUT_PHRASES)


def random_booking_success() -> str:
    return random.choice(BOOKING_SUCCESS_PHRASES).format(theater=THEATER_NAME)


def random_cancel_success() -> str:
    return random.choice(CANCEL_SUCCESS_PHRASES).format(theater=THEATER_NAME)


def random_stale_callback() -> str:
    return random.choice(STALE_CALLBACK_PHRASES)
