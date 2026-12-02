import pytest
from django.test import Client

@pytest.fixture
def api_client():
    return Client()

#1. ТЕСТЫ ДЛЯ ОЧЕРЕДИ (GET /api/alerts/)
@pytest.mark.django_db
def test_get_alerts_empty_list(api_client):
    """Проверяем, что пустая база возвращает пустой список (200 OK)"""
    response = api_client.get('/api/alerts/')
    assert response.status_code == 200
    assert isinstance(response.json(), list)
    assert len(response.json()) == 0

#2. ТЕСТЫ ДЛЯ КАРТОЧКИ (GET /api/alerts/{id}/)
@pytest.mark.django_db
def test_get_alert_details_not_found(api_client):
    """Проверяем, что при запросе несуществующего ID возвращается 404"""
    response = api_client.get('/api/alerts/non-existent-id-999/')
    assert response.status_code == 404


#3. ТЕСТЫ ДЛЯ ПРИНЯТИЯ РЕШЕНИЯ (POST /api/alerts/{id}/decision/)
@pytest.mark.django_db
def test_post_decision_reject_without_comment(api_client):
    """
    Проверяем валидацию (Требование ТИ-42): 
    Если отклоняем группу, но не пишем комментарий — сервер должен вернуть 400.
    """
    payload = {
        "status": "rejected"
        # comment намеренно не передаем
    }
    response = api_client.post('/api/alerts/1/decision/', data=payload, format='json')
    
    assert response.status_code == 400
    # Проверяем, что в ответе есть поле 'comment' (указание на ошибку)
    assert 'comment' in response.json()

@pytest.mark.django_db
def test_post_decision_reject_with_comment(api_client):
    """Проверяем, что с комментарием запрос проходит валидацию (возвращает 200 или 404, если группы нет)"""
    payload = {
        "status": "rejected",
        "comment": "Это ложное срабатывание, клиенты — семья"
    }
    response = api_client.post('/api/alerts/1/decision/', data=payload, format='json')
    
    # Если алерта нет, вернется 404. Если есть — 200. Главное, что не 400.
    assert response.status_code in [200, 404]

#4. ТЕСТЫ ДЛЯ REPLAY (POST /api/replay/)
@pytest.mark.django_db
def test_post_replay_success(api_client):
    """Проверяем запуск повторной обработки (должен вернуть 202 Accepted)"""
    payload = {
        "start_time": "2026-01-01T10:00:00Z",
        "end_time": "2026-01-02T12:00:00Z"
    }
    response = api_client.post('/api/replay/', data=payload, format='json')
    
    assert response.status_code == 202

@pytest.mark.django_db
def test_post_replay_validation_error(api_client):
    """Проверяем, что если передать кривые даты, сервер вернет 400 Bad Request"""
    payload = {
        "start_time": "invalid-date",
        "end_time": "invalid-date"
    }
    response = api_client.post('/api/replay/', data=payload, format='json')
    
    assert response.status_code == 400


#5. Транзакции группы
@pytest.mark.django_db
def test_get_transactions(api_client):
    """Тест: Получение списка транзакций """
    response = api_client.get('/api/alerts/1/transactions/')
    # Если группы нет, будет 404. Если есть — 200.
    assert response.status_code in [200, 404]
    if response.status_code == 200:
        data = response.json()
        assert isinstance(data, list)

#6. Данные для графа
@pytest.mark.django_db
def test_get_graph_with_params(api_client):
    """Тест: Получение графа с параметрами (ТИ-25, ФТ-16)"""
    response = api_client.get('/api/graph/?client_id=test-1&depth=2')
    # Ожидаем 200, так как граф можно строить для любого клиента
    assert response.status_code == 200
    data = response.json()
    assert 'nodes' in data
    assert 'edges' in data

#7. Статистика
@pytest.mark.django_db
def test_get_stats(api_client):
    """Тест: Получение сводной статистики (ТИ-17)"""
    response = api_client.get('/api/stats/')
    assert response.status_code == 200
    data = response.json()
    # Проверяем наличие ключевых полей
    assert 'alerts' in data or 'events' in data

#8. Внедрение схемы
@pytest.mark.django_db
def test_inject_scheme(api_client):
    """Тест: Внедрение мошеннической схемы (ТИ-47)"""
    payload = {"scheme_type": "fast_chain"}
    response = api_client.post('/api/generator/inject/', data=payload, format='json')
    assert response.status_code == 202
    # Проверяем, что вернулось сообщение (если API реализовано)
    if response.status_code == 202:
        assert 'status' in response.json() or 'message' in response.json()

#9. Статус Replay
@pytest.mark.django_db
def test_replay_status(api_client):
    """Тест: Получение статуса Replay (ТИ-45)"""
    response = api_client.get('/api/replay/test-id/status/')
    assert response.status_code in [200, 404]
    if response.status_code == 200:
        data = response.json()
        assert 'progress' in data or 'result' in data

#10. Просмотр порогов
@pytest.mark.django_db
def test_get_thresholds(api_client):
    """Тест: Получение текущих порогов (ФТ-30)"""
    response = api_client.get('/api/admin/thresholds/')
    assert response.status_code == 200
    assert isinstance(response.json(), list)

#11. Изменение порога
@pytest.mark.django_db
def test_update_threshold(api_client):
    """Тест: Изменение порога (ФТ-30)"""
    payload = {"rule_name": "shared_device", "new_value": 2}
    response = api_client.put('/api/admin/thresholds/', data=payload, format='json')
    assert response.status_code in [200, 404]
    if response.status_code == 200:
        assert response.json().get('status') == 'success'

#12. Журнал отклоненных событий
@pytest.mark.django_db
def test_get_rejected_events(api_client):
    """Тест: Получение списка отклоненных событий (ФТ-5)"""
    response = api_client.get('/api/admin/rejected-events/')
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    # Если в базе есть отклоненные события, проверяем их структуру
    if len(data) > 0:
        assert 'raw' in data[0]
        assert 'reason' in data[0]