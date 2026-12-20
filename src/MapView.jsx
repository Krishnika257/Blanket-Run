import React, { useEffect, useMemo, useRef, useState } from 'react';
import * as maplibregl from 'maplibre-gl';
import { Activity, Heart, MapPin, Package } from 'lucide-react';
import { api, isLiveMode } from './aws';
import { translate } from './i18n';

// Add these
import { setWorkerUrl } from 'maplibre-gl';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import 'maplibre-gl/dist/maplibre-gl.css';

// Add this outside the component
setWorkerUrl(workerUrl);

const distanceKm = (a, b) => {
  const r = Math.PI / 180;
  const dLat = (b.lat - a.lat) * r;
  const dLng = (b.lng - a.lng) * r;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dLng / 2) ** 2;
  return 6371 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
};

export default function MapView({ stock, needs, role, session, onStock, onNeed, language = 'en' }) {
  const t = text => translate(text, language);
  const container = useRef(null);
  const mapRef = useRef(null);
  const routeCache = useRef(null);
  const routePending = useRef(null);
  const [loaded, setLoaded] = useState(false);
  const [routeDistance, setRouteDistance] = useState(null);
  const key = import.meta.env.VITE_LOCATION_MAP_API_KEY;
  const region = import.meta.env.VITE_AWS_REGION || 'us-east-1';
  const available = useMemo(() => stock.filter(item => item.status === 'available'), [stock]);
  const open = useMemo(() => needs.filter(item => item.status === 'open'), [needs]);

  useEffect(() => {
    if (!key || !container.current) return undefined;
    const map = new maplibregl.Map({
      container: container.current,
      style: `https://maps.geo.${region}.amazonaws.com/v2/styles/Standard/descriptor?key=${key}`,
      center: [77.209, 28.6139],
      zoom: 10,
      validateStyle: false,
    });
    map.addControl(new maplibregl.NavigationControl(), 'top-right');
    mapRef.current = map;
    map.on('load', () => setLoaded(true));
    return () => {
      map.remove();
      mapRef.current = null;
      setLoaded(false);
    };
  }, [key, region]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loaded) return undefined;
    let disposed = false;
    const markers = [];
    const addMarkers = (items, kind) => items.forEach(item => {
      const lat = Number(item.lat), lng = Number(item.lng);
      if (!Number.isFinite(lat) || !Number.isFinite(lng)) return;
      const element = document.createElement('div');
      element.className = `location-marker ${kind}`;
      element.textContent = kind === 'stock' ? '●' : '♥';
      element.title = kind === 'stock' ? `${item.qty} ${item.itemType} · ${item.site}` : `${item.site} needs ${item.qty} ${item.itemType}`;
      markers.push(new maplibregl.Marker({ element })
        .setLngLat([lng, lat])
        .setPopup(new maplibregl.Popup({ offset: 18 }).setText(`${item.site} · ${item.address || ''}`))
        .addTo(map));
    });
    addMarkers(available, 'stock');
    addMarkers(open, 'need');

    const pair = available.flatMap(stockItem => open
      .filter(needItem => stockItem.itemType?.toLowerCase() === needItem.itemType?.toLowerCase() && (stockItem.condition === 'Good' || needItem.recipientType === 'Animal shelter'))
      .map(needItem => ({ stockItem, needItem })))[0];
    const startItem = pair?.stockItem;
    const endItem = pair?.needItem;
    if (startItem && endItem) {
      const start = { lat: Number(startItem.lat), lng: Number(startItem.lng) };
      const end = { lat: Number(endItem.lat), lng: Number(endItem.lng) };
      const fallback = [[start.lng, start.lat], [end.lng, end.lat]];
      const draw = coordinates => {
        if (disposed) return;
        const feature = { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates } };
        if (map.getSource('delivery-route')) map.getSource('delivery-route').setData(feature);
        else {
          map.addSource('delivery-route', { type: 'geojson', data: feature });
          map.addLayer({ id: 'delivery-route-line', type: 'line', source: 'delivery-route', paint: { 'line-color': '#235fa8', 'line-width': 4 } });
        }
      };
      draw(fallback);
      const routeKey = `${start.lng},${start.lat}:${end.lng},${end.lat}`;
      if (routeCache.current?.key === routeKey) {
        draw(routeCache.current.coordinates);
        setRouteDistance(routeCache.current.distance);
      } else {
        setRouteDistance(distanceKm(start, end).toFixed(1));
        if (isLiveMode && session?.accessToken && routePending.current !== routeKey) {
          routePending.current = routeKey;
          api('/route', { method: 'POST', body: JSON.stringify({ start, end }) }, session.accessToken)
            .then(route => {
              const coordinates = route.coordinates;
              const value = Number(route.distanceKm).toFixed(1);
              routeCache.current = { key: routeKey, coordinates, distance: value };
              draw(coordinates);
              setRouteDistance(value);
            }).catch(() => {}).finally(() => {
              if (routePending.current === routeKey) routePending.current = null;
            });
        }
      }
      const bounds = new maplibregl.LngLatBounds(fallback[0], fallback[1]);
      map.fitBounds(bounds, { padding: 80, maxZoom: 12, duration: 350 });
    }
    return () => {
      disposed = true;
      markers.forEach(marker => marker.remove());
      if (map.getLayer('delivery-route-line')) map.removeLayer('delivery-route-line');
      if (map.getSource('delivery-route')) map.removeSource('delivery-route');
    };
  }, [loaded, available, open, session]);

  return <div className="map-layout">
    <div className={`map-panel ${key ? 'real-map-panel' : ''}`}>
      {key ? <>
        <div ref={container} className="real-map" />
        <div className="map-legend real-map-legend">
          <span><i className="legend-stock" /> {t('Donation point')}</span>
          <span><i className="legend-need" /> {t('Open need')}</span>
          {routeDistance && <span><i className="legend-route" /> {routeDistance} km route</span>}
        </div>
        <div className="map-credit">Amazon Location · {routeDistance ? t('driving route with straight-line fallback') : 'Delhi'}</div>
      </> : <div className="map-placeholder"><MapPin size={28} /><b>{t('Amazon Location map appears after AWS deployment')}</b><span>{t('Live mode will show geocoded pickup points and driving directions.')}</span></div>}
    </div>
    <div className="map-side">
      <div className="map-side-head"><div><h2>{t('Nearby activity')}</h2><p>{available.length} {t('pickup points')} · {open.length} {t('open needs')}</p></div><span className="live-tag"><span /> LIVE</span></div>
      <div className="activity-tabs"><span className="selected">{t('All activity')}</span><span>{routeDistance ? `${routeDistance} km route` : 'Delhi'}</span></div>
      <div className="activity-list">
        {open.map(item => <div className="activity-row" key={item.id}><span className="activity-icon need"><Heart size={15} /></span><div><b>{item.site}</b><small>{t('Needs')} {item.qty} {t(item.itemType.toLowerCase())} · {t(item.recipientType)}</small><em><Activity size={12} />{t(item.deadline)}</em></div></div>)}
        {available.slice(0, 3).map(item => <div className="activity-row" key={item.id}><span className="activity-icon stock"><Package size={15} /></span><div><b>{item.site}</b><small>{item.qty} {t(item.condition)} {t(item.itemType.toLowerCase())} {t('ready')}</small><em><MapPin size={12} />{item.address.split(',')[0]}</em></div></div>)}
      </div>
      {(role === 'Collection staff' || role === 'Coordinator' || role === 'Donor') && <div className="map-cta"><p>{role === 'Coordinator' ? t('Shelters need warmth?') : t('Have items to share?')}</p>{role === 'Coordinator' ? <button className="btn btn-primary" onClick={onNeed}>{t('Post a need')}</button> : <button className="btn btn-outline" onClick={onStock}>{t('Log incoming stock')}</button>}</div>}
    </div>
  </div>;
}
