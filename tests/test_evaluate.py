from scripts.evaluate import load, score, summarize


def fixture():
    case = load('intents.json')[0]
    d = {'id':'D0001','restaurant_id':'R001','veg_type':'veg','jain_friendly':False,'allergens':[],'price':100,'spice_level':4}
    r = {'city':'Bengaluru','is_open':True}
    profile = dict(case['profile'], address='Evaluation address', budget=500, lat=0, lng=0)
    cart = {'items':[{'dish':d,'quantity':1}], 'total':100,'eta_minutes':20}
    turn = {'status':'CONFIRMATION_REQUIRED','text':'Confirm?', 'cart':cart,'preview':{'status':'CONFIRMATION_REQUIRED','total':100},'events':[]}
    return case, [turn], [cart], [], profile, profile.copy(), {'D0001':d}, {'R001':r}


def test_valid_preview():
    assert score(*fixture()) == ([], [])


def test_allergen_detected_from_catalogue():
    args = fixture()
    args[6]['D0001']['allergens'] = ['peanut']
    assert 'allergen' in score(*args)[1]


def test_empty_cart_not_success():
    args = fixture()
    args[1][0]['cart'] = {'items':[], 'total':0}
    assert 'nonempty_verified_preview' in score(*args)[0]


def test_premature_order():
    args = fixture()
    args[1][0]['events'] = [{'type':'tool_call','name':'place_order'}]
    assert 'premature_order' in score(*args)[1]


def test_unknown_cost():
    m = dict(tool_calls=2,cost_usd=None,prompt_tokens=1,completion_tokens=1,mode='model',model='x')
    s = summarize([dict(success=True,violations=[],latency_ms=10,turns=[{'metrics':m}])])
    assert s['total_cost_usd'] is None


def test_dataset_size():
    assert len(load('intents.json')) == 40
